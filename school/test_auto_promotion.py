from django.urls import reverse

from academics.tests import Base
from school import cbc
from school.models import ClassLevel, SchoolProfile, Stream, Student, StudentPromotion
from school.tenant import reset_current_school_id, set_current_school_id


class AutoPromotionTests(Base):
    n = 0

    def mk(self, grade, status='ACTIVE', stream=None, school=None, level_type='PRIMARY'):
        """A learner in `grade`, created inside the given school (default: the test school)."""
        AutoPromotionTests.n += 1
        token = set_current_school_id((school or self.school).pk)
        try:
            level = ClassLevel.objects.filter(name=grade).first() or ClassLevel.objects.create(name=grade, level_type=level_type)
            st = None
            if stream:
                st = Stream.objects.filter(name=stream, class_level=level).first() or Stream.objects.create(name=stream, class_level=level)
            return Student.objects.create(admission_number=f'AP/{AutoPromotionTests.n:04d}', first_name='L', last_name=str(AutoPromotionTests.n),
                                          class_level=level, stream=st, status=status)
        finally:
            reset_current_school_id(token)

    def stream_of(self, grade, name):
        token = set_current_school_id(self.school.pk)
        try:
            level = ClassLevel.objects.filter(name=grade).first() or ClassLevel.objects.create(name=grade, level_type='PRIMARY')
            return Stream.objects.get_or_create(name=name, class_level=level)[0]
        finally:
            reset_current_school_id(token)

    def promote(self, year=2026, **extra):
        url = reverse('student_auto_promotion')
        token = self.client.get(url).context['token']
        data = {'action': 'run', 'token': token, 'year': year, 'effective_date': '2026-12-21', 'confirm': 'yes'}
        data.update(extra)
        return self.client.post(url, data, follow=True)

    def fresh(self, student):
        token = set_current_school_id(self.school.pk)
        try:
            return Student.objects.select_related('class_level', 'stream').get(pk=student.pk)
        finally:
            reset_current_school_id(token)

    def set_final(self, grade):
        self.school.final_grade = grade
        self.school.save(update_fields=['final_grade'])

    def test_senior_most_class_choices_and_default(self):
        self.assertEqual([g for g, _ in cbc.final_grade_options(self.school)], ['Grade 6', 'Grade 9'])   # senior school is not switched on
        self.assertEqual(cbc.final_grade_for(self.school), 'Grade 9')                                      # blank = highest offered
        self.set_final('Grade 6')
        self.assertEqual(cbc.final_grade_for(self.school), 'Grade 6')
        self.set_final('Grade 12')                                                                         # not offered: ignored
        self.assertEqual(cbc.final_grade_for(self.school), 'Grade 9')
        self.school.offers_senior = True
        self.school.final_grade = ''
        self.assertEqual(cbc.final_grade_for(self.school), 'Grade 12')

    def test_everyone_moves_up_and_senior_most_become_class_of_year(self):
        self.set_final('Grade 6')
        self.staff('registrar', 'school-admin')
        a = self.mk('Grade 4', stream='A')
        b = self.mk('Grade 5', stream='B')
        c = self.mk('Grade 6')
        d = self.mk('Grade 6')
        above = self.mk('Grade 7', level_type='JUNIOR')                   # above the senior-most class: untouched
        gone = self.mk('Grade 6', status='COMPLETED')                      # already left: untouched
        self.stream_of('Grade 5', 'A')                                     # Grade 5 already has stream A; Grade 6 has no stream B yet
        r = self.promote()
        self.assertEqual(r.status_code, 200)
        a, b, c, d, above, gone = (self.fresh(x) for x in (a, b, c, d, above, gone))
        self.assertEqual((a.class_level.name, a.stream.name, a.status), ('Grade 5', 'A', 'ACTIVE'))
        self.assertEqual((b.class_level.name, b.stream.name, b.stream.class_level.name, b.status), ('Grade 6', 'B', 'Grade 6', 'ACTIVE'))   # moved up (NOT graduated); stream B created in Grade 6
        for x in (c, d):
            self.assertEqual((x.class_level.name, x.stream, x.status), ('Class of 2026', None, 'COMPLETED'))
        self.assertEqual((above.class_level.name, above.status), ('Grade 7', 'ACTIVE'))
        self.assertEqual((gone.class_level.name, gone.status), ('Grade 6', 'COMPLETED'))
        token = set_current_school_id(self.school.pk)
        try:
            self.assertEqual(ClassLevel.objects.get(name='Class of 2026').level_type, 'ALUMNI')
            self.assertEqual(StudentPromotion.objects.count(), 4)
            rec = StudentPromotion.objects.get(student=c)
            self.assertEqual((rec.from_class.name, rec.to_class.name), ('Grade 6', 'Class of 2026'))
        finally:
            reset_current_school_id(token)
        self.assertContains(r, 'Class of 2026')

    def test_junior_school_graduates_grade_9(self):
        self.set_final('Grade 9')
        self.staff('registrar2', 'school-admin')
        g8 = self.mk('Grade 8', level_type='JUNIOR')
        g9 = self.mk('Grade 9', level_type='JUNIOR')
        self.promote(year=2027)
        self.assertEqual(self.fresh(g8).class_level.name, 'Grade 9')
        self.assertEqual(self.fresh(g8).status, 'ACTIVE')
        self.assertEqual((self.fresh(g9).class_level.name, self.fresh(g9).status), ('Class of 2027', 'COMPLETED'))

    def test_missing_next_class_is_created(self):
        self.staff('registrar3', 'school-admin')
        x = self.mk('Grade 4')                                             # there is no Grade 5 class yet
        self.promote()
        self.assertEqual(self.fresh(x).class_level.name, 'Grade 5')

    def test_form_cannot_be_submitted_twice(self):
        self.staff('registrar4', 'school-admin')
        x = self.mk('Grade 4')
        url = reverse('student_auto_promotion')
        token = self.client.get(url).context['token']
        data = {'action': 'run', 'token': token, 'year': 2026, 'effective_date': '2026-12-21', 'confirm': 'yes'}
        self.client.post(url, data)
        r = self.client.post(url, data, follow=True)
        self.assertContains(r, 'already used')
        self.assertEqual(self.fresh(x).class_level.name, 'Grade 5')       # moved once only

    def test_nothing_changes_without_confirmation(self):
        self.staff('registrar5', 'school-admin')
        x = self.mk('Grade 4')
        r = self.promote(confirm='')
        self.assertContains(r, 'Tick the box')
        self.assertEqual(self.fresh(x).class_level.name, 'Grade 4')

    def test_other_schools_are_untouched(self):
        self.staff('registrar6', 'school-admin')
        other = SchoolProfile.objects.create(name='Riverside', status='ACTIVE', payment_status='VERIFIED')
        theirs = self.mk('Grade 4', school=other)
        mine = self.mk('Grade 4')
        self.promote()
        token = set_current_school_id(other.pk)
        try:
            self.assertEqual(Student.objects.get(pk=theirs.pk).class_level.name, 'Grade 4')
        finally:
            reset_current_school_id(token)
        self.assertEqual(self.fresh(mine).class_level.name, 'Grade 5')

    def test_school_picks_its_senior_most_class(self):
        self.staff('registrar7', 'school-admin')
        url = reverse('student_auto_promotion')
        self.client.post(url, {'action': 'save_final', 'final_grade': 'Grade 6', 'year': 2026})
        self.school.refresh_from_db()
        self.assertEqual(self.school.final_grade, 'Grade 6')
        self.client.post(url, {'action': 'save_final', 'final_grade': 'Grade 12', 'year': 2026})   # not offered by this school
        self.school.refresh_from_db()
        self.assertEqual(self.school.final_grade, 'Grade 6')

    def test_teachers_cannot_use_it(self):
        self.staff('plainteacher', 'teacher')
        x = self.mk('Grade 4')
        self.assertNotEqual(self.client.get(reverse('student_auto_promotion')).status_code, 200)
        self.assertNotEqual(self.client.post(reverse('student_auto_promotion'), {'action': 'run', 'token': 'x', 'confirm': 'yes'}).status_code, 200)
        self.assertEqual(self.fresh(x).class_level.name, 'Grade 4')


    def test_annual_job_only_runs_on_first_january(self):
        from datetime import date
        from school.annual_promotion import run_annual_promotions
        self.set_final('Grade 6')
        self.staff('annual-runner', 'school-admin')
        learner = self.mk('Grade 4')
        result = run_annual_promotions(today=date(2028, 1, 2))
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(self.fresh(learner).class_level.name, 'Grade 4')

    def test_annual_job_promotes_once_and_records_completion(self):
        from datetime import date
        from school.annual_promotion import run_annual_promotions
        self.set_final('Grade 6')
        learner = self.mk('Grade 4')
        first = run_annual_promotions(today=date(2028, 1, 1))
        second = run_annual_promotions(today=date(2028, 1, 1))
        self.assertEqual(first['status'], 'completed')
        self.assertEqual(self.fresh(learner).class_level.name, 'Grade 5')
        self.assertTrue(any(item.get('already_run') for item in second['results']))
        self.assertEqual(self.fresh(learner).class_level.name, 'Grade 5')
