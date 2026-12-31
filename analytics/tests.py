from datetime import date
from decimal import Decimal

from django.urls import reverse

from academics.tests import Base, PW
from school.models import ClassLevel, Stream, Subject, Student, Examination, Mark, StaffMember, Guardian
from school.tenant import set_current_school_id, reset_current_school_id
from .engine import compute_exam, previous_exam, student_history, class_trend, Grader, settings_for
from .models import GradingScheme, GradeBandDef, SubjectAllocation, PerformanceTarget


class Ctx:
    def __init__(self, pk):
        self.pk = pk

    def __enter__(self):
        self.t = set_current_school_id(self.pk)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


class AnalyticsBase(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.f3 = ClassLevel.objects.create(name='Grade 12', level_type='SENIOR')  # senior CBC class → CBC scale
            cls.east = Stream.objects.create(name='East', class_level=cls.f3)
            cls.west = Stream.objects.create(name='West', class_level=cls.f3)
            cls.subs = {}
            for code, name in [('101', 'English'), ('102', 'Kiswahili'), ('121', 'Mathematics'), ('231', 'Biology')]:
                s = Subject.objects.create(name=name, code=code)
                s.class_level.add(cls.f3)
                cls.subs[name] = s
            cls.t1 = StaffMember.objects.create(full_name='Mr Otieno', staff_number='T1', role='Teacher')
            people = [('A1', 'Achieng', 'F', cls.east), ('A2', 'Brian', 'M', cls.east), ('A3', 'Chebet', 'F', cls.west), ('A4', 'Daudi', 'M', cls.west), ('A5', 'Esther', 'F', cls.west)]
            cls.st = {}
            for adm, first, g, stream in people:
                cls.st[first] = Student.objects.create(admission_number=adm, first_name=first, last_name='Test', gender=g, class_level=cls.f3, stream=stream)
            cls.cat = Examination.objects.create(name='Opener', academic_year=cls.year, term=cls.term, class_level=cls.f3, date=date(2028, 1, 20), maximum_marks=100)
            cls.mid = Examination.objects.create(name='Mid-term', academic_year=cls.year, term=cls.term, class_level=cls.f3, date=date(2028, 2, 20), maximum_marks=100)
            # Opener: English, Kiswahili, Maths, Biology
            opener = {'Achieng': [70, 66, 60, 58], 'Brian': [50, 55, 45, 40], 'Chebet': [82, 80, 85, 79], 'Daudi': [40, 38, 30, 25], 'Esther': [60, 62, 64, 66]}
            mid = {'Achieng': [80, 78, 75, 72], 'Brian': [48, 50, 40, 35], 'Chebet': [80, 80, 80, 80], 'Daudi': [55, 50, 52, 45], 'Esther': [80, 80, 80, 80]}
            for exam, data in ((cls.cat, opener), (cls.mid, mid)):
                for first, scores in data.items():
                    for name, sc in zip(['English', 'Kiswahili', 'Mathematics', 'Biology'], scores):
                        Mark.objects.create(examination=exam, student=cls.st[first], subject=cls.subs[name], score=Decimal(sc), teacher=cls.t1 if name == 'Mathematics' else None)

    def ctx(self):
        return Ctx(self.school.pk)


class EngineTests(AnalyticsBase):
    def test_cbc_grades_points_and_ties(self):
        with self.ctx():
            a = compute_exam(self.mid, use_cache=False)
            rows = {r['student'].first_name: r for r in a['rows']}
            # Chebet and Esther both all 80s → EE2, 7 points, tied 1st; Achieng next
            self.assertEqual(rows['Chebet']['mean_grade'], 'EE2')
            self.assertEqual(rows['Chebet']['position'], 1)
            self.assertEqual(rows['Esther']['position'], 1)
            self.assertEqual(rows['Achieng']['position'], 3)
            self.assertEqual(rows['Esther']['stream_position'], 1)
            self.assertEqual(rows['Achieng']['stream_position'], 1)
            self.assertEqual(rows['Brian']['stream_position'], 2)
            self.assertEqual(rows['Brian']['marks'][self.subs['Mathematics'].pk]['grade'], 'AE1')  # 40 → AE1 (4 points)
            self.assertEqual(a['size'], 5)
            self.assertEqual(a['compare'], self.cat)
            # mean of student mean points
            means = [r['mean_points'] for r in a['rows']]
            self.assertEqual(a['overall']['mean_points'], (sum(means) / 5).quantize(Decimal('0.01')))

    def test_deviation_improvement_and_positions_change(self):
        with self.ctx():
            a = compute_exam(self.mid, use_cache=False)
            rows = {r['student'].first_name: r for r in a['rows']}
            self.assertGreater(rows['Daudi']['prev']['deviation'], 0)
            self.assertLess(rows['Brian']['prev']['deviation'], 0)
            self.assertIn('Esther', [r['student'].first_name for r in a['improved']])
            self.assertIn('Daudi', [r['student'].first_name for r in a['improved']])
            self.assertIn('Brian', [r['student'].first_name for r in a['dropped']])
            self.assertEqual(a['movement']['compared'], 5)
            self.assertIsNotNone(a['overall']['deviation'])
            self.assertEqual(previous_exam(self.mid), self.cat)
            self.assertIsNone(previous_exam(self.cat))

    def test_subject_stream_gender_teacher_analysis(self):
        with self.ctx():
            SubjectAllocation.objects.create(stream=self.west, subject=self.subs['English'], teacher=self.t1)
            PerformanceTarget.objects.create(class_level=self.f3, subject=self.subs['English'], target_points=Decimal('9'))
            a = compute_exam(self.mid, use_cache=False)
            eng = next(s for s in a['subject_stats'] if s['subject'].name == 'English')
            self.assertEqual(eng['entries'], 5)
            self.assertEqual(sum(c for _, c in eng['grades']), 5)
            self.assertEqual(eng['target'], Decimal('9'))
            self.assertIsNotNone(eng['vs_target'])
            self.assertIn('Mr Otieno', eng['teachers'])
            self.assertEqual(sorted(s['rank'] for s in a['subject_stats'])[0], 1)
            names = [s['name'] for s in a['stream_stats']]
            self.assertEqual(set(names), {'East', 'West'})
            self.assertEqual(a['stream_stats'][0]['name'], 'West')  # West mean is higher
            self.assertEqual(a['gender']['F']['entries'], 3)
            self.assertTrue(any(t['teacher'] == 'Mr Otieno' and t['subject'].name == 'Mathematics' for t in a['teacher_stats']))
            self.assertEqual(sum(g['count'] for g in a['overall']['grade_dist']), 5)

    def test_best_n_with_compulsory_and_subject_scheme(self):
        with self.ctx():
            cfg = settings_for(self.school)
            cfg.best_n_subjects = 3
            cfg.save()
            cfg.compulsory_subjects.add(self.subs['Mathematics'])
            a = compute_exam(self.cat, compare=None, use_cache=False)
            daudi = next(r for r in a['rows'] if r['student'].first_name == 'Daudi')
            counted = [sid for sid, e in daudi['marks'].items() if e['counted']]
            self.assertEqual(len(counted), 3)
            self.assertIn(self.subs['Mathematics'].pk, counted)  # compulsory even though weakest-but-one
            self.assertNotIn(self.subs['Biology'].pk, counted)
            # stricter maths scale
            s = GradingScheme.objects.create(name='Maths strict')
            s.subjects.add(self.subs['Mathematics'])
            GradeBandDef.objects.create(scheme=s, grade='EE1', minimum=90, points=8)
            GradeBandDef.objects.create(scheme=s, grade='BE2', minimum=0, points=1)
            g = Grader(self.school, self.f3)
            self.assertEqual(g.grade(Decimal('85'), self.subs['Mathematics'].pk)[0], 'BE2')
            self.assertEqual(g.grade(Decimal('85'), self.subs['English'].pk)[0], 'EE1')

    def test_cbe_scheme_for_junior_and_history_and_trend(self):
        with self.ctx():
            self.assertEqual(Grader(self.school, self.level).grade(Decimal('92'))[0], 'EE1')  # Grade 7 is JUNIOR
            h = student_history(self.st['Daudi'])
            self.assertEqual([x['exam'].pk for x in h['history']], [self.cat.pk, self.mid.pk])
            self.assertEqual(set(h['subjects']), {'English', 'Kiswahili', 'Mathematics', 'Biology'})
            t = class_trend([self.cat, self.mid])
            self.assertEqual(len(t['overall']), 2)
            self.assertEqual(set(t['streams']), {'East', 'West'})


class PageTests(AnalyticsBase):
    def test_teacher_cannot_see_analysis_unless_granted(self):
        u = self.staff('t_plain', 'teacher')
        self.assertIn(self.client.get(reverse('analytics_home')).status_code, (302, 403))
        from school.models import SchoolMembership
        m = SchoolMembership.objects.get(user=u)
        m.extra_permissions = ['analytics.view']
        m.save()
        self.assertEqual(self.client.get(reverse('analytics_exam', args=[self.mid.pk])).status_code, 200)
        # a viewer cannot change the comparison or open the planner
        self.assertEqual(self.client.post(reverse('analytics_exam', args=[self.mid.pk]), {'action': 'set_compare', 'compare': 'none'}).status_code, 403)
        self.assertIn(self.client.get(reverse('analytics_planner')).status_code, (302, 403))

    def test_principal_pages_and_exports(self):
        self.staff('p_an', 'principal')
        self.assertEqual(self.client.get(reverse('analytics_home')).status_code, 200)
        for tab in ('overview', 'merit', 'subjects', 'streams', 'teachers', 'gender', 'movement'):
            r = self.client.get(reverse('analytics_exam', args=[self.mid.pk]), {'tab': tab})
            self.assertEqual(r.status_code, 200, tab)
        self.assertContains(self.client.get(reverse('analytics_exam', args=[self.mid.pk]), {'tab': 'merit', 'stream': self.west.pk}), 'Chebet')
        self.assertEqual(self.client.get(reverse('analytics_exam', args=[self.mid.pk]), {'compare': 'none'}).status_code, 200)
        for exp, magic in (('merit_pdf', b'%PDF'), ('report_pdf', b'%PDF'), ('slips_pdf', b'%PDF'), ('merit_xlsx', b'PK'), ('analysis_xlsx', b'PK')):
            r = self.client.get(reverse('analytics_exam', args=[self.mid.pk]), {'export': exp})
            self.assertEqual(r.status_code, 200, exp)
            self.assertTrue(r.content.startswith(magic), exp)
        self.assertEqual(self.client.get(reverse('analytics_trends'), {'level': self.f3.pk}).status_code, 200)
        self.assertEqual(self.client.get(reverse('analytics_student', args=[self.st['Esther'].pk])).status_code, 200)
        self.assertTrue(self.client.get(reverse('analytics_slip', args=[self.mid.pk, self.st['Esther'].pk])).content.startswith(b'%PDF'))
        for tab in ('ranking', 'grading', 'teachers', 'targets'):
            self.assertEqual(self.client.get(reverse('analytics_settings'), {'tab': tab}).status_code, 200, tab)


    def test_dos_changes_settings(self):
        self.staff('dos_an', 'dos')
        r = self.client.post(reverse('analytics_settings'), {'action': 'settings', 's-ranking_basis': 'MARKS', 's-best_n_subjects': '7', 's-min_subjects_ranked': '1',
                                                             's-show_positions_to_families': 'on', 's-show_class_size': 'on',
                                                             's-compulsory_subjects': [self.subs['English'].pk]})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            cfg = settings_for(self.school)
            self.assertEqual((cfg.ranking_basis, cfg.best_n_subjects), ('MARKS', 7))
            band = GradeBandDef.objects.filter(scheme__preset='CBE', grade='EE1').first()
        r = self.client.post(reverse('analytics_settings'), {'action': 'scheme', 'scheme': band.scheme_id, f'g{band.scheme_id}-name': 'School CBC scale',
                                                             f'grade_{band.pk}': 'EE1', f'min_{band.pk}': '78', f'pts_{band.pk}': '8'})
        self.assertEqual(r.status_code, 302)
        band.refresh_from_db()
        self.assertEqual(band.minimum, Decimal('78'))
        r = self.client.post(reverse('analytics_settings'), {'action': 'allocation', 'stream': self.east.pk, f'teacher_{self.subs["Biology"].pk}': self.t1.pk})
        with self.ctx():
            self.assertTrue(SubjectAllocation.objects.filter(stream=self.east, subject=self.subs['Biology']).exists())
        self.client.post(reverse('analytics_settings'), {'action': 'targets', 'level': self.f3.pk, 'target_all': '8.5', f'target_{self.subs["English"].pk}': '9'})
        with self.ctx():
            self.assertEqual(PerformanceTarget.objects.filter(class_level=self.f3).count(), 2)

    def test_family_sees_own_child_only(self):
        with self.ctx():
            Guardian.objects.get(user=self.parent_user).students.add(self.st['Esther'])
        self.client.force_login(self.parent_user)
        # parent_user is also linked to Baraka (Base) → picker page
        r = self.client.get(reverse('portal_performance'))
        self.assertIn(r.status_code, (200, 302))
        self.assertEqual(self.client.get(reverse('analytics_student', args=[self.st['Esther'].pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('analytics_student', args=[self.st['Daudi'].pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('analytics_exam', args=[self.mid.pk])).status_code in (302, 403), True)
        self.assertTrue(self.client.get(reverse('analytics_slip', args=[self.mid.pk, self.st['Esther'].pk])).content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('analytics_slip', args=[self.mid.pk, self.st['Daudi'].pk])).status_code, 403)


class PlannerAndComparisonTests(AnalyticsBase):
    def test_new_year_three_terms_and_series_exams(self):
        self.staff('dp_an', 'deputy-principal')
        r = self.client.post(reverse('analytics_planner'), {'action': 'new_year', 'name': '2029', 't1s': '2029-01-06', 't1e': '2029-04-04', 't2s': '2029-04-28',
                                                            't2e': '2029-08-01', 't3s': '2029-08-25', 't3e': '2029-10-30', 'current': 'on'})
        self.assertEqual(r.status_code, 302)
        from school.models import AcademicYear, Term
        with self.ctx():
            y = AcademicYear.objects.get(name='2029')
            self.assertTrue(y.is_current)
            terms = list(Term.objects.filter(academic_year=y).order_by('start_date'))
            self.assertEqual([t.name for t in terms], ['Term 1', 'Term 2', 'Term 3'])
        makes = [f'{t.pk}:{self.f3.pk}:{s}' for t in terms for s in ('OPENER', 'MIDTERM', 'ENDTERM')]
        r = self.client.post(reverse('analytics_planner'), {'action': 'create_exams', 'year': y.pk, 'make': makes, 'maximum_marks': '100'})
        self.assertEqual(r.status_code, 302)
        self.client.post(reverse('analytics_planner'), {'action': 'create_exams', 'year': y.pk, 'make': makes})  # no duplicates
        with self.ctx():
            exams = Examination.objects.filter(academic_year=y, class_level=self.f3)
            self.assertEqual(exams.count(), 9)
            self.assertEqual(set(exams.values_list('series', flat=True)), {'OPENER', 'MIDTERM', 'ENDTERM'})
            self.assertTrue(exams.filter(name='Mid-term Term 2').exists())
        self.assertEqual(self.client.get(reverse('analytics_planner'), {'year': y.pk}).status_code, 200)
        bad = self.client.post(reverse('analytics_planner'), {'action': 'new_year', 'name': '2030', 't1s': '2030-05-01', 't1e': '2030-04-01', 't2s': '2030-06-01',
                                                              't2e': '2030-07-01', 't3s': '2030-08-01', 't3e': '2030-09-01'})
        with self.ctx():
            self.assertFalse(AcademicYear.objects.filter(name='2030').exists())

    def test_admin_chosen_comparison_is_used_everywhere(self):
        with self.ctx():
            other = Examination.objects.create(name='Joint mock', series='MOCK', academic_year=self.year, term=self.term, class_level=self.f3, date=date(2028, 1, 5))
            Mark.objects.create(examination=other, student=self.st['Brian'], subject=self.subs['English'], score=Decimal(90))
            self.assertEqual(compute_exam(self.mid)['compare'], self.cat)  # automatic: exam just before
        self.staff('pr_cmp', 'principal')
        page = self.client.get(reverse('analytics_exam', args=[self.mid.pk]), {'compare': other.pk})
        self.assertContains(page, 'Make this the official comparison')
        r = self.client.post(reverse('analytics_exam', args=[self.mid.pk]), {'action': 'set_compare', 'compare': other.pk})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            a = compute_exam(self.mid)
            self.assertEqual(a['compare'], other)
            brian = next(r for r in a['rows'] if r['student'].first_name == 'Brian')
            self.assertIsNotNone(brian['prev'])
        self.client.post(reverse('analytics_exam', args=[self.mid.pk]), {'action': 'set_compare', 'compare': 'none'})
        with self.ctx():
            self.assertIsNone(compute_exam(self.mid)['compare'])


class ComponentAndCBCTests(AnalyticsBase):
    def test_cbc_scale_from_attachment(self):
        from analytics.engine import Grader
        with self.ctx():
            g7 = Grader(self.school, self.level)  # Grade 7 (junior) → CBC
            for pct, grade in ((85, 'EE1'), (84.99, 'EE2'), (73, 'EE2'), (72, 'ME1'), (61, 'ME1'), (60, 'ME2'), (50, 'ME2'), (49, 'AE1'),
                               (37, 'AE1'), (36, 'AE2'), (25, 'AE2'), (24, 'BE1'), (13, 'BE1'), (12, 'BE2'), (0, 'BE2')):
                self.assertEqual(g7.grade(Decimal(str(pct)))[0], grade, pct)
            self.assertEqual(g7.grade(Decimal('85'))[1], 8)
            from school.models import ClassLevel
            g10 = ClassLevel.objects.create(name='Grade 10', level_type='SENIOR')
            self.assertEqual(Grader(self.school, g10).max_points, 8)  # senior CBC also on the 8-level scale

    def test_written_and_project_weighting_x_y(self):
        from analytics.components import save_entry, combined_percent
        with self.ctx():
            ex = Examination.objects.create(name='Mid-term', series='MIDTERM', academic_year=self.year, term=self.term, class_level=self.f3, maximum_marks=100,
                                            component_mode='BOTH', written_weight=70, project_weight=30, project_maximum=50)
            eng, mat = self.subs['English'], self.subs['Mathematics']
            save_entry(ex, self.st['Achieng'], eng, Decimal('80'), Decimal('40'))  # 80% × .7 + 80% × .3 = 80
            self.assertEqual(Mark.objects.get(examination=ex, student=self.st['Achieng'], subject=eng).score, Decimal('80.00'))
            save_entry(ex, self.st['Brian'], eng, Decimal('60'), Decimal('50'))  # 60×.7 + 100×.3 = 72
            self.assertEqual(Mark.objects.get(examination=ex, student=self.st['Brian'], subject=eng).score, Decimal('72.00'))
            save_entry(ex, self.st['Chebet'], eng, Decimal('70'), None)  # project not yet in → written alone
            self.assertEqual(Mark.objects.get(examination=ex, student=self.st['Chebet'], subject=eng).score, Decimal('70.00'))
            save_entry(ex, self.st['Daudi'], eng, 'X', None)
            self.assertEqual(Mark.objects.get(examination=ex, student=self.st['Daudi'], subject=eng).status, 'X')
            save_entry(ex, self.st['Daudi'], mat, Decimal('50'), Decimal('25'))
            save_entry(ex, self.st['Chebet'], eng, None, None)  # clearing removes the mark
            self.assertFalse(Mark.objects.filter(examination=ex, student=self.st['Chebet'], subject=eng).exists())
            proj = Examination.objects.create(name='Project', academic_year=self.year, term=self.term, class_level=self.f3, component_mode='PROJECT', project_maximum=20)
            self.assertEqual(combined_percent(proj, None, Decimal('15')), Decimal('75'))
            a = compute_exam(ex, compare=None, use_cache=False)
            daudi = next(r for r in a['rows'] if r['student'].first_name == 'Daudi')
            self.assertEqual(daudi['special'], {eng.pk: 'X'})
            self.assertEqual(daudi['n'], 1)  # X not counted
            es = next(s for s in a['subject_stats'] if s['subject'].pk == eng.pk)
            self.assertEqual((es['entries'], es['absent']), (2, 1))

    def test_marks_entry_page_and_excel_round_trip(self):
        with self.ctx():
            ex = Examination.objects.create(name='End-term', series='ENDTERM', academic_year=self.year, term=self.term, class_level=self.f3, maximum_marks=100,
                                            component_mode='BOTH', written_weight=60, project_weight=40, project_maximum=40)
        self.staff('t_marks', 'teacher')
        eng = self.subs['English']
        self.assertEqual(self.client.get(reverse('examination_marks', args=[ex.pk])).status_code, 302)  # goes to the new entry page
        r = self.client.get(reverse('marks_entry', args=[ex.pk]), {'subject': eng.pk})
        self.assertContains(r, 'Project /40')
        st = self.st
        self.client.post(reverse('marks_entry', args=[ex.pk]), {'subject': eng.pk, f'w_{st["Achieng"].pk}': '90', f'p_{st["Achieng"].pk}': '30',
                                                                 f's_{st["Brian"].pk}': 'X', f'w_{st["Chebet"].pk}': '150'})
        with self.ctx():
            self.assertEqual(Mark.objects.get(examination=ex, student=st['Achieng'], subject=eng).score, Decimal('84.00'))  # 54 + 30
            self.assertEqual(Mark.objects.get(examination=ex, student=st['Brian'], subject=eng).status, 'X')
            self.assertFalse(Mark.objects.filter(examination=ex, student=st['Chebet'], subject=eng).exists())  # 150 rejected
        tpl = self.client.get(reverse('marks_entry', args=[ex.pk]), {'template': 'xlsx', 'all': '1'})
        self.assertTrue(tpl.content.startswith(b'PK'))
        import io
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(tpl.content))
        ws = next(w for w in wb.worksheets if 'Mathematics' in w.title)
        for row in ws.iter_rows(min_row=3):
            if row[0].value == st['Esther'].admission_number:
                row[3].value, row[4].value = 70, 'Y'
            if row[0].value == st['Daudi'].admission_number:
                row[3].value, row[4].value = 40, 20
        buf = io.BytesIO()
        wb.save(buf)
        from django.core.files.uploadedfile import SimpleUploadedFile
        r = self.client.post(reverse('marks_entry', args=[ex.pk]), {'action': 'upload', 'file': SimpleUploadedFile('m.xlsx', buf.getvalue())})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            mat = self.subs['Mathematics']
            self.assertEqual(Mark.objects.get(examination=ex, student=st['Daudi'], subject=mat).score, Decimal('44.00'))  # 24 + 20
            self.assertEqual(Mark.objects.get(examination=ex, student=st['Esther'], subject=mat).status, 'Y')


class SchoolStructureTests(AnalyticsBase):
    def test_categories_drive_grades_and_class_registration(self):
        from school.cbc import allowed_grades
        self.school.offers_early, self.school.offers_primary, self.school.offers_junior, self.school.offers_senior = False, False, True, True
        self.school.save()
        self.assertEqual(allowed_grades(self.school), ['Grade 7', 'Grade 8', 'Grade 9', 'Grade 10', 'Grade 11', 'Grade 12'])
        self.assertEqual(self.school.school_type, 'COMPREHENSIVE')
        self.staff('adm_cls', 'school-admin')
        r = self.client.post(reverse('stream_management'), {'grade': 'Grade 11', 'names': 'Yellow, Blue'})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            g11 = ClassLevel.objects.get(name='Grade 11')
            self.assertEqual(g11.level_type, 'SENIOR')
            self.assertEqual(sorted(g11.streams.values_list('name', flat=True)), ['Blue', 'Yellow'])
        self.client.post(reverse('stream_management'), {'grade': 'PP1', 'names': 'Rose'})  # pre-primary not offered
        with self.ctx():
            self.assertFalse(ClassLevel.objects.filter(name='PP1').exists())
        self.assertContains(self.client.get(reverse('stream_management')), 'Grade 11 Yellow')

    def test_registration_with_categories(self):
        from school.models import SchoolProfile
        r = self.client.post(reverse('school_register'), {'school_name': 'Mulot Girls', 'kra_pin': 'P051234567Z', 'registrant_role': 'OWNER', 'ownership': 'PRIVATE', 'categories': ['JUNIOR', 'SENIOR'], 'username': 'mulotadmin@gmail.com',
                                                          'admin_phone': '0712345678', 'admin_name': 'Mulot Admin', 'admin_email': 'admin@gmail.com', 'password1': 'V3ry-strong-pass!',
                                                          'password2': 'V3ry-strong-pass!'})
        self.assertEqual(r.status_code, 200)
        s = SchoolProfile.objects.get(name='Mulot Girls')
        self.assertEqual((s.offers_primary, s.offers_junior, s.offers_senior), (False, True, True))
        r = self.client.post(reverse('school_register'), {'school_name': 'No Category', 'kra_pin': 'P051234567Z', 'registrant_role': 'OWNER', 'ownership': 'PRIVATE', 'username': 'nc@gmail.com', 'admin_phone': '0712345678', 'admin_name': 'N C', 'admin_email': 'nc@x.example',
                                                          'password1': 'V3ry-strong-pass!', 'password2': 'V3ry-strong-pass!'})
        self.assertFalse(SchoolProfile.objects.filter(name='No Category').exists())


class PapersAndAdminsTests(AnalyticsBase):
    def test_dos_sets_papers_per_class_and_analysis_uses_it(self):
        self.staff('dos_pp', 'dos')
        eng, kis, mat, bio = (self.subs[n] for n in ('English', 'Kiswahili', 'Mathematics', 'Biology'))
        r = self.client.post(reverse('analytics_settings'), {'action': 'papers', 'level': self.f3.pk, 'papers_to_sit': '3', 'min_papers_ranked': '2',
                                                             'compulsory': [mat.pk]})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            a = compute_exam(self.cat, compare=None, use_cache=False)
            self.assertEqual(a['papers']['to_sit'], 3)
            self.assertEqual(a['papers']['compulsory'], ['Mathematics'])
            daudi = next(r for r in a['rows'] if r['student'].first_name == 'Daudi')
            self.assertEqual(daudi['n_counted'], 3)
            self.assertTrue(daudi['marks'][mat.pk]['counted'])
            # a learner with only one paper is listed but not ranked, and flagged incomplete
            Mark.objects.filter(examination=self.cat, student=self.st['Brian']).exclude(subject=eng).delete()
            a = compute_exam(self.cat, compare=None, use_cache=False)
            brian = next(r for r in a['rows'] if r['student'].first_name == 'Brian')
            self.assertIsNone(brian['position'])
            self.assertIn(brian, a['papers']['incomplete'])
        self.assertContains(self.client.get(reverse('analytics_settings'), {'tab': 'papers', 'level': self.f3.pk}), 'Papers to be sat')
        bad = self.client.post(reverse('analytics_settings'), {'action': 'papers', 'level': self.f3.pk, 'papers_to_sit': '2', 'min_papers_ranked': '5'})
        from .models import ClassPaperRule
        with self.ctx():
            self.assertEqual(ClassPaperRule.objects.get(class_level=self.f3).papers_to_sit, 3)
        self.client.post(reverse('analytics_settings'), {'action': 'papers', 'level': self.f3.pk, 'clear': '1'})
        with self.ctx():
            self.assertFalse(ClassPaperRule.objects.filter(class_level=self.f3).exists())

    def test_teacher_cannot_set_papers(self):
        self.staff('t_pp', 'teacher')
        r = self.client.post(reverse('analytics_settings'), {'action': 'papers', 'level': self.f3.pk, 'papers_to_sit': '3'})
        self.assertIn(r.status_code, (302, 403))

    def test_principal_appoints_analysis_admin_but_dos_cannot(self):
        hod = self.staff('hod_t', 'teacher')
        from school.models import SchoolMembership
        hm = SchoolMembership.objects.get(user=hod)
        self.staff('dos_ap', 'dos')
        self.assertEqual(self.client.post(reverse('analytics_settings'), {'action': 'admins', f'present_{hm.pk}': '1', f'access_{hm.pk}': 'manage'}).status_code, 403)
        self.staff('pr_ap', 'principal')
        self.assertContains(self.client.get(reverse('analytics_settings'), {'tab': 'admins'}), 'Who can do exam analysis')
        self.client.post(reverse('analytics_settings'), {'action': 'admins', f'present_{hm.pk}': '1', f'access_{hm.pk}': 'manage'})
        hm.refresh_from_db()
        self.assertEqual(sorted(hm.extra_permissions), ['analytics.manage', 'analytics.view'])
        self.client.force_login(hod)
        self.assertEqual(self.client.get(reverse('analytics_planner')).status_code, 200)
        self.staff('pr_ap2', 'principal')
        self.client.post(reverse('analytics_settings'), {'action': 'admins', f'present_{hm.pk}': '1', f'access_{hm.pk}': ''})
        hm.refresh_from_db()
        self.assertEqual(hm.extra_permissions, [])


class SubjectOutOfTests(AnalyticsBase):
    def test_teacher_sets_out_of_and_analysis_uses_percentage(self):
        from analytics.models import SubjectOutOf
        with self.ctx():
            ex = Examination.objects.create(name='CAT 1', academic_year=self.year, term=self.term, class_level=self.f3, maximum_marks=100, component_mode='WRITTEN')
        eng, mat = self.subs['English'], self.subs['Mathematics']
        self.staff('t_outof', 'teacher')
        url = reverse('marks_entry', args=[ex.pk])
        a = self.st['Achieng']
        # English entered out of 100 first (exam default), then the teacher says the paper was out of 40
        self.client.post(url, {'subject': eng.pk, f'w_{a.pk}': '30'})
        r = self.client.post(url, {'action': 'out_of', 'subject': eng.pk, 'written_out_of': '20'}, follow=True)
        self.assertContains(r, 'above 20')                           # 30 > 20 is refused
        self.client.post(url, {'action': 'out_of', 'subject': eng.pk, 'written_out_of': '40'})
        with self.ctx():
            self.assertEqual(SubjectOutOf.objects.get(examination=ex, subject=eng).written_out_of, 40)
            m = Mark.objects.get(examination=ex, student=a, subject=eng)
            self.assertEqual(m.score, Decimal('75.00'))                # 30/40 → 75%
            self.assertIn('30/40', m.remarks)
        r = self.client.post(url, {'subject': eng.pk, f'w_{a.pk}': '45'}, follow=True)
        self.assertContains(r, 'between 0 and 40')
        # Maths out of 60
        self.client.post(url, {'action': 'out_of', 'subject': mat.pk, 'written_out_of': '60'})
        self.client.post(url, {'subject': mat.pk, f'w_{a.pk}': '48'})
        r = self.client.get(url, {'subject': mat.pk})
        self.assertContains(r, 'Written /60')
        self.assertContains(r, '80.0%')
        with self.ctx():
            res = compute_exam(ex, compare=None, use_cache=False)
            row = next(x for x in res['rows'] if x['student'].pk == a.pk)
            self.assertEqual(row['marks'][eng.pk]['pct'], Decimal('75'))
            self.assertEqual(row['marks'][mat.pk]['pct'], Decimal('80'))
            self.assertEqual(row['mean_pct'], Decimal('77.50'))
        tpl = self.client.get(url, {'subject': mat.pk, 'template': 'xlsx'})
        from openpyxl import load_workbook
        import io
        ws = load_workbook(io.BytesIO(tpl.content)).active
        self.assertEqual(ws['D2'].value, 'Written (out of 60)')
