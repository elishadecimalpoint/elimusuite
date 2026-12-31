"""Pre-primary (Baby Class, Playgroup 1–2, PP1–PP2) and tertiary (TVET / college / TVC, Year 1–4, two or three semesters)."""
from django.apps import apps
from django.urls import reverse

from analytics.tests import AnalyticsBase
from school.cbc import allowed_grades, level_type_for, categories_for, sort_key
from school.models import SchoolProfile, ClassLevel, Term, AcademicYear

PW = 'V3ry-strong-pass!'


class LevelDefinitionTests(AnalyticsBase):
    def test_order_and_level_types(self):
        s = SchoolProfile(name='x', offers_early=True, offers_primary=True, offers_junior=False, offers_senior=False, offers_tertiary=True)
        grades = allowed_grades(s)
        self.assertEqual(grades[:7], ['Baby Class', 'Playgroup 1', 'Playgroup 2', 'PP1', 'PP2', 'Grade 1', 'Grade 2'])
        self.assertEqual(grades[-4:], ['Year 1', 'Year 2', 'Year 3', 'Year 4'])
        self.assertEqual(sorted(['Year 1', 'Grade 3', 'PP1', 'Baby Class', 'Playgroup 2'], key=sort_key), ['Baby Class', 'Playgroup 2', 'PP1', 'Grade 3', 'Year 1'])
        self.assertEqual([level_type_for(n) for n in ('Baby Class', 'Playgroup 1', 'PP2', 'Grade 4', 'Grade 8', 'Grade 11', 'Year 3', 'Form 2')], ['PP', 'PP', 'PP', 'PRIMARY', 'JUNIOR', 'SENIOR', 'TERTIARY', 'OTHER'])

    def test_only_offered_levels_are_allowed(self):
        self.assertEqual(allowed_grades(SchoolProfile(name='y', offers_early=False, offers_primary=True, offers_junior=False, offers_senior=False))[0], 'Grade 1')
        self.assertEqual(allowed_grades(SchoolProfile(name='z', offers_early=True, offers_primary=False, offers_junior=False, offers_senior=False)), ['Baby Class', 'Playgroup 1', 'Playgroup 2', 'PP1', 'PP2'])
        self.assertEqual(categories_for(None), ['EARLY', 'PRIMARY', 'JUNIOR'])

    def test_existing_schools_keep_their_access_after_migration(self):
        migration = __import__('school.migrations.0024_early_childhood_and_tertiary', fromlist=['keep_existing_access'])
        SchoolProfile.objects.filter(pk=self.school.pk).update(offers_primary=False, offers_early=True)   # e.g. a Senior-only school: the new field defaulted on
        migration.keep_existing_access(apps, None)
        self.school.refresh_from_db()
        self.assertFalse(self.school.offers_early)
        SchoolProfile.objects.filter(pk=self.school.pk).update(offers_primary=True, offers_early=True)
        migration.keep_existing_access(apps, None)
        self.school.refresh_from_db()
        self.assertTrue(self.school.offers_early)


class ClassRegistrationTests(AnalyticsBase):
    def test_register_pre_primary_and_tertiary_classes(self):
        self.school.offers_early, self.school.offers_tertiary, self.school.tertiary_type = True, True, 'TVET'
        self.school.save()
        self.staff('adm_lv', 'school-admin')
        self.client.post(reverse('stream_management'), {'grade': 'Baby Class', 'names': 'Ducklings'})
        self.client.post(reverse('stream_management'), {'grade': 'Playgroup 2', 'names': 'Stars'})
        self.client.post(reverse('stream_management'), {'grade': 'Year 1', 'names': 'Diploma in ICT, Certificate in Electrical'})
        with self.ctx():
            self.assertEqual(ClassLevel.objects.get(name='Baby Class').level_type, 'PP')
            self.assertEqual(ClassLevel.objects.get(name='Playgroup 2').level_type, 'PP')
            y1 = ClassLevel.objects.get(name='Year 1')
            self.assertEqual(y1.level_type, 'TERTIARY')
            self.assertEqual(sorted(y1.streams.values_list('name', flat=True)), ['Certificate in Electrical', 'Diploma in ICT'])

    def test_tertiary_not_offered_is_refused(self):
        self.staff('adm_lv2', 'school-admin')
        self.client.post(reverse('stream_management'), {'grade': 'Year 2', 'names': 'Diploma'})
        with self.ctx():
            self.assertFalse(ClassLevel.objects.filter(name='Year 2').exists())


class TertiaryRegistrationTests(AnalyticsBase):
    def post(self, **kw):
        d = {'school_name': 'Sot Technical Institute', 'ownership': 'PUBLIC', 'categories': ['TERTIARY'], 'tertiary_type': 'TVET', 'tertiary_semesters': '3', 'registrant_role': 'PRINCIPAL',
             'username': 'sotadmin@gmail.com', 'admin_phone': '0712345678', 'admin_name': 'Sot Admin', 'admin_email': 'sot@gmail.com', 'password1': PW, 'password2': PW}
        d.update(kw)
        return self.client.post(reverse('school_register'), d)

    def test_tertiary_school_registers_with_type_and_semesters(self):
        self.assertEqual(self.post().status_code, 200)
        s = SchoolProfile.objects.get(name='Sot Technical Institute')
        self.assertEqual((s.offers_tertiary, s.offers_primary, s.offers_early, s.tertiary_type, s.tertiary_semesters), (True, False, False, 'TVET', 3))
        self.assertEqual(s.tertiary_label(), 'TVET institution')
        self.assertEqual(s.period_name, 'Semester')

    def test_type_is_required_and_other_needs_a_name(self):
        self.post(tertiary_type='')
        self.assertFalse(SchoolProfile.objects.filter(name='Sot Technical Institute').exists())
        r = self.post(tertiary_type='OTHER', tertiary_type_other='')
        self.assertContains(r, 'say what kind of institution')
        self.post(tertiary_type='OTHER', tertiary_type_other='Teachers training college')
        s = SchoolProfile.objects.get(name='Sot Technical Institute')
        self.assertEqual(s.tertiary_label(), 'Teachers training college')

    def test_mixed_school_keeps_terms_label_and_default_registration_includes_pre_primary(self):
        self.post(categories=['EARLY', 'PRIMARY', 'TERTIARY'], tertiary_type='COLLEGE', tertiary_semesters='2')
        s = SchoolProfile.objects.get(name='Sot Technical Institute')
        self.assertEqual((s.offers_early, s.offers_primary, s.period_name, s.tertiary_semesters), (True, True, 'Term', 2))
        form = self.client.get(reverse('school_register')).context['form']
        self.assertEqual(form.fields['categories'].initial, ['EARLY', 'PRIMARY', 'JUNIOR'])

    def test_school_details_validation_and_clearing(self):
        self.staff('adm_det', 'school-admin')
        base = {'name': self.school.name, 'ownership': 'PRIVATE', 'currency': 'KES', 'offers_early': 'on', 'tertiary_semesters': '2'}
        r = self.client.post(reverse('school_details'), dict(base, offers_tertiary='on'))
        self.assertContains(r, 'what kind of tertiary institution')
        self.client.post(reverse('school_details'), dict(base, offers_tertiary='on', tertiary_type='TVC', tertiary_semesters='3'))
        self.school.refresh_from_db()
        self.assertEqual((self.school.offers_tertiary, self.school.tertiary_type, self.school.tertiary_semesters), (True, 'TVC', 3))
        self.client.post(reverse('school_details'), base)
        self.school.refresh_from_db()
        self.assertEqual((self.school.offers_tertiary, self.school.tertiary_type), (False, ''))


class SemesterPlannerTests(AnalyticsBase):
    def semester_post(self, n, **extra):
        d = {'action': 'new_year', 'name': '2029'}
        for i in range(1, n + 1):
            d[f's{i}s'] = f'2029-{(i - 1) * 4 + 1:02d}-05'
            d[f's{i}e'] = f'2029-{(i - 1) * 4 + 3:02d}-28'
        d.update(extra)
        return self.client.post(reverse('analytics_planner'), d)

    def test_tertiary_only_school_creates_semesters_not_terms(self):
        self.school.offers_early = self.school.offers_primary = self.school.offers_junior = self.school.offers_senior = False
        self.school.offers_tertiary, self.school.tertiary_type, self.school.tertiary_semesters = True, 'TVET', 3
        self.school.save()
        self.staff('adm_pl', 'school-admin')
        self.assertEqual(self.semester_post(3).status_code, 302)
        with self.ctx():
            y = AcademicYear.objects.get(name='2029')
            self.assertEqual(list(Term.objects.filter(academic_year=y).order_by('start_date').values_list('name', flat=True)), ['Semester 1', 'Semester 2', 'Semester 3'])
        page = self.client.get(reverse('analytics_planner'), {'year': y.pk})
        self.assertContains(page, 'Semester 3')
        self.assertNotContains(page, 'Add Term')

    def test_two_semester_institution_cannot_add_a_third(self):
        self.school.offers_early = self.school.offers_primary = self.school.offers_junior = self.school.offers_senior = False
        self.school.offers_tertiary, self.school.tertiary_type, self.school.tertiary_semesters = True, 'COLLEGE', 2
        self.school.save()
        self.staff('adm_pl2', 'school-admin')
        self.semester_post(2)
        with self.ctx():
            y = AcademicYear.objects.get(name='2029')
        self.client.post(reverse('analytics_planner'), {'action': 'add_semester', 'year': y.pk, 'start': '2029-09-01', 'end': '2029-11-30'})
        with self.ctx():
            self.assertEqual(Term.objects.filter(academic_year=y).count(), 2)

    def test_mixed_school_gets_terms_and_semesters_and_each_gets_its_own_classes(self):
        self.school.offers_tertiary, self.school.tertiary_type, self.school.tertiary_semesters = True, 'TVC', 2
        self.school.save()
        with self.ctx():
            ClassLevel.objects.create(name='Year 1', level_type='TERTIARY')
        self.staff('adm_pl3', 'school-admin')
        d = {'t1s': '2029-01-06', 't1e': '2029-04-04', 't2s': '2029-04-28', 't2e': '2029-08-01', 't3s': '2029-08-25', 't3e': '2029-10-30'}
        self.semester_post(2, **d)
        with self.ctx():
            y = AcademicYear.objects.get(name='2029')
            self.assertEqual(Term.objects.filter(academic_year=y).count(), 5)
            sem1 = Term.objects.get(academic_year=y, name='Semester 1')
            t1 = Term.objects.get(academic_year=y, name='Term 1')
        page = self.client.get(reverse('analytics_planner'), {'year': y.pk})
        html = page.content.decode()
        self.assertIn(f'value="{sem1.pk}:', html)
        year1 = ClassLevel.objects.get(name='Year 1')
        self.assertIn(f'value="{sem1.pk}:{year1.pk}:OPENER"', html)
        self.assertNotIn(f'value="{t1.pk}:{year1.pk}:OPENER"', html)   # tertiary classes are planned by semester, not term
