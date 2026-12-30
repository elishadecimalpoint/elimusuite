import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from academics.tests import PW, Base
from payroll.models import PayProfile, Payslip, PayrollRun
from school.models import (AcademicYear, AttendanceRecord, ClassLevel, FeeCharge, FeeItem, Guardian, Mark, Payment, SchoolMembership, SchoolProfile, StaffMember, Student, Subject)
from school.tenant import reset_current_school_id, set_current_school_id
from . import ask as ask_engine, automation, kpis
from .models import (AutomationLog, AutomationRule, LearnerComment, LearnerDocument, LearnerExtra, LeavingRecord, LearningMaterial, LiveClass, Mention, OptionalEnrolment,
                     SchoolSite, SitePost, StaffAttendance, Visitor)

User = get_user_model()


class Ctx:
    """Run a block inside a school's tenant context."""
    def __init__(self, school):
        self.school = school

    def __enter__(self):
        self.t = set_current_school_id(self.school.pk)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


class PlusBase(Base):
    def ctx(self, school=None):
        return Ctx(school or self.school)

    def other_school(self):
        o = SchoolProfile.objects.create(name='Riverside Prep', code='RIVER', status='ACTIVE', payment_status='VERIFIED')
        from school.access_control import ensure_default_roles
        ensure_default_roles(o)
        return o


class PermissionTests(PlusBase):
    def test_new_permissions_reach_the_right_roles(self):
        from school.access_control import ROLE_SPECS
        has = lambda role, p: p in ROLE_SPECS[role][1]
        self.assertTrue(has('school-admin', 'learnerplus.manage') and has('school-admin', 'website.manage'))
        self.assertTrue(has('gatekeeper', 'visitors.manage') and not has('gatekeeper', 'learnerplus.view'))
        self.assertTrue(has('teacher', 'elearning.manage') and not has('teacher', 'leaving.manage'))
        self.assertFalse(has('teacher', 'automations.manage'))

    def test_pages_are_closed_to_roles_without_the_permission(self):
        self.staff('plainteacher', 'teacher')
        for name in ('leaving_list', 'visitors_home', 'staff_attendance', 'site_settings', 'automations_home', 'optional_subjects'):
            r = self.client.get(reverse(name))
            self.assertIn(r.status_code, (302, 403), name)
        self.assertEqual(self.client.get(reverse('live_classes')).status_code, 200)       # teachers may use e-learning
        self.assertEqual(self.client.get(reverse('learner_profile', args=[self.student.pk])).status_code, 200)

    def test_role_sync_is_additive(self):
        import importlib
        mig = importlib.import_module('schoolplus.migrations.0002_sync_role_permissions')
        from django.apps import apps
        from school.models import SchoolRole
        role = SchoolRole.objects.get(school=self.school, code='teacher')
        role.permissions = ['attendance.view', 'custom.keep']
        role.save()
        mig.forwards(apps, None)
        role.refresh_from_db()
        self.assertIn('custom.keep', role.permissions)
        self.assertIn('elearning.manage', role.permissions)


class LearnerProfileTests(PlusBase):
    def test_extra_details_documents_and_comments(self):
        admin = self.staff('admin1', 'school-admin')
        url = reverse('learner_profile', args=[self.student.pk])
        self.assertContains(self.client.get(url), 'Baraka Mutua')
        r = self.client.post(url + '?tab=details', {'upi_number': 'C4CA423', 'nationality': 'Kenyan', 'religion': 'Christian', 'blood_group': 'O+', 'residence': 'BOARDING', 'house': 'Twiga'}, follow=True)
        self.assertContains(r, 'C4CA423')
        with self.ctx():
            self.assertEqual(LearnerExtra.objects.get(student=self.student).house, 'Twiga')
        up = SimpleUploadedFile('birth.pdf', b'%PDF-1.4 test', content_type='application/pdf')
        r = self.client.post(url + '?tab=documents', {'category': 'BIRTH', 'title': 'Birth certificate', 'file': up}, follow=True)
        self.assertContains(r, 'Birth certificate')
        with self.ctx():
            doc = LearnerDocument.objects.get(student=self.student)
        dl = self.client.get(reverse('learner_doc', args=[doc.pk]))
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl['X-Content-Type-Options'], 'nosniff')
        bad = SimpleUploadedFile('virus.exe', b'MZ', content_type='application/octet-stream')
        r = self.client.post(url + '?tab=documents', {'category': 'OTHER', 'title': 'x', 'file': bad})
        self.assertContains(r, 'Upload a PDF')
        # comment with an @mention of a colleague
        mate = User.objects.create_user('colleague', password=PW, is_staff=True)
        mm = SchoolMembership.objects.create(school=self.school, user=mate)
        from school.models import SchoolRole
        mm.roles.add(SchoolRole.objects.get(school=self.school, code='teacher'))
        self.client.post(url + '?tab=comments', {'body': 'Please follow up on fees @colleague and @nobody'})
        with self.ctx():
            self.assertEqual(LearnerComment.objects.count(), 1)
            self.assertEqual(list(Mention.objects.values_list('user__username', flat=True)), ['colleague'])
        self.client.force_login(mate)
        self.assertContains(self.client.get(reverse('my_mentions')), 'Please follow up')

    def test_every_tab_opens_for_staff_with_and_without_edit_rights(self):
        for role in ('school-admin', 'teacher'):
            self.staff(f'tabs_{role}', role)
            with self.ctx():
                OptionalEnrolment.objects.get_or_create(student=self.student, subject=self.maths, academic_year=self.year)
            for tab in ('details', 'documents', 'comments', 'optionals', 'leaving', 'nonsense'):
                r = self.client.get(reverse('learner_profile', args=[self.student.pk]) + f'?tab={tab}')
                self.assertEqual(r.status_code, 200, f'{role} {tab}')
        self.assertContains(self.client.get(reverse('learner_profile', args=[self.student.pk]) + '?tab=optionals'), 'Mathematics')

    def test_documents_are_private_to_their_school_and_role(self):
        self.staff('admin2', 'school-admin')
        with self.ctx():
            doc = LearnerDocument.objects.create(student=self.student, title='Secret', category='OTHER', file=SimpleUploadedFile('s.pdf', b'%PDF'))
        o = self.other_school()
        outsider = User.objects.create_user('outsider', password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=o, user=outsider)
        from school.models import SchoolRole
        m.roles.add(SchoolRole.objects.get(school=o, code='school-admin'))
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse('learner_doc', args=[doc.pk])).status_code, 404)
        self.client.logout()
        self.assertIn(self.client.get(reverse('learner_doc', args=[doc.pk])).status_code, (302, 403))

    def test_student_page_links_to_full_profile(self):
        self.staff('admin3', 'school-admin')
        self.assertContains(self.client.get(reverse('student_detail', args=[self.student.pk])), reverse('learner_profile', args=[self.student.pk]))


class LeavingTests(PlusBase):
    def test_clearance_then_certificate(self):
        self.staff('admin4', 'school-admin')
        r = self.client.get(reverse('leaving_start', args=[self.student.pk]), follow=True)
        self.assertContains(r, 'System check')
        with self.ctx():
            rec = LeavingRecord.objects.get(student=self.student)
        url = reverse('leaving_edit', args=[rec.pk])
        base = {'reason': 'TRANSFER', 'leaving_date': '2028-03-01', 'destination': 'Alliance High', 'conduct': 'Good'}
        self.client.post(url, {**base, 'action': 'issue', 'fees_cleared': 'on'}, follow=True)          # not everything cleared
        with self.ctx():
            rec.refresh_from_db()
            self.assertEqual(rec.status, 'DRAFT')
            self.assertEqual(Student.objects.get(pk=self.student.pk).status, 'ACTIVE')
        full = {**base, 'action': 'issue', 'fees_cleared': 'on', 'library_cleared': 'on', 'property_returned': 'on', 'boarding_cleared': 'on'}
        r = self.client.post(url, full, follow=True)
        with self.ctx():
            rec.refresh_from_db()
            st = Student.objects.get(pk=self.student.pk)
        self.assertEqual((rec.status, st.status), ('ISSUED', 'TRANSFERRED'))
        self.assertRegex(rec.certificate_number, r'^LC/\d{4}/0001$')
        pdf = self.client.get(reverse('leaving_certificate', args=[rec.pk]))
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertContains(self.client.get(url), 'Print leaving certificate')

    def test_system_check_shows_fee_balance(self):
        self.staff('admin5', 'school-admin')
        with self.ctx():
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
            Payment.objects.create(student=self.student, term=self.term, receipt_number='R1', amount=Decimal('4000'))
            rec = LeavingRecord.objects.create(student=self.student)
        self.assertContains(self.client.get(reverse('leaving_edit', args=[rec.pk])), '6,000.00')


class AlumniAndOptionalTests(PlusBase):
    def test_alumni_lists_completed_learners_and_filters_by_year(self):
        self.staff('admin6', 'school-admin')
        with self.ctx():
            alumni = ClassLevel.objects.create(name='Class of 2026', level_type='ALUMNI')
            Student.objects.create(admission_number='ADM/9', first_name='Old', last_name='Boy', class_level=alumni, status='COMPLETED')
        r = self.client.get(reverse('alumni_list') + '?year=2026')
        self.assertContains(r, 'Old Boy')
        self.assertNotContains(r, 'Baraka')
        self.assertEqual(self.client.get(reverse('alumni_list') + '?export=csv')['Content-Type'], 'text/csv')

    def test_optional_subject_enrolment(self):
        self.staff('admin7', 'school-admin')
        with self.ctx():
            art = Subject.objects.create(name='Art and Craft')
        q = f'?class={self.level.pk}&subject={art.pk}&year={self.year.pk}'
        r = self.client.post(reverse('optional_subjects') + q, {'class': self.level.pk, 'subject': art.pk, 'year': self.year.pk, 'learner': [self.student.pk]}, follow=True)
        self.assertContains(r, '1 learner(s) enrolled')
        with self.ctx():
            self.assertEqual(OptionalEnrolment.objects.filter(subject=art).count(), 1)
        self.client.post(reverse('optional_subjects') + q, {'class': self.level.pk, 'subject': art.pk, 'year': self.year.pk})   # untick everyone
        with self.ctx():
            self.assertEqual(OptionalEnrolment.objects.filter(subject=art).count(), 0)


class StaffVisitorTests(PlusBase):
    def test_staff_attendance_register_and_report(self):
        self.staff('admin8', 'school-admin')
        with self.ctx():
            a = StaffMember.objects.create(full_name='Jane Teacher', staff_number='T1')
            b = StaffMember.objects.create(full_name='John Cook', staff_number='S1')
        url = reverse('staff_attendance') + '?date=2028-02-01'
        self.assertContains(self.client.get(url), 'Jane Teacher')
        self.client.post(reverse('staff_attendance'), {'date': '2028-02-01', f'status_{a.pk}': 'PRESENT', f'status_{b.pk}': 'ABSENT', f'note_{b.pk}': 'Sick', f'in_{a.pk}': '07:30'})
        with self.ctx():
            self.assertEqual(StaffAttendance.objects.get(staff=b, date=date(2028, 2, 1)).status, 'ABSENT')
            self.assertEqual(StaffAttendance.objects.get(staff=a, date=date(2028, 2, 1)).time_in, time(7, 30))
        r = self.client.get(reverse('staff_attendance_report') + '?month=2028-02')
        self.assertContains(r, 'Jane Teacher')
        self.assertContains(r, '100%')
        self.assertEqual(self.client.get(reverse('staff_attendance_report') + '?month=2028-02&export=csv')['Content-Type'], 'text/csv')

    def test_visitor_sign_in_and_out(self):
        self.staff('admin9', 'school-admin')
        r = self.client.post(reverse('visitors_home'), {'name': 'Peter Supplier', 'purpose': 'Deliver books', 'person_visited': 'Librarian', 'badge_number': 'V12'}, follow=True)
        self.assertContains(r, 'Peter Supplier')
        with self.ctx():
            v = Visitor.objects.get()
            self.assertIsNone(v.time_out)
        self.client.post(reverse('visitor_out', args=[v.pk]))
        with self.ctx():
            self.assertIsNotNone(Visitor.objects.get().time_out)
        self.assertEqual(self.client.get(reverse('visitors_home') + '?export=csv')['Content-Type'], 'text/csv')

    def test_gatekeeper_can_use_visitors_but_not_learner_documents(self):
        self.staff('gate1', 'gatekeeper')
        self.assertEqual(self.client.get(reverse('visitors_home')).status_code, 200)
        self.assertIn(self.client.get(reverse('learner_profile', args=[self.student.pk])).status_code, (302, 403))


class WebsiteTests(PlusBase):
    def test_public_site_only_when_published_and_isolated(self):
        self.school.code = 'HILL'
        self.school.save(update_fields=['code'])
        url = reverse('public_site', args=['HILL'])
        self.assertEqual(self.client.get(url).status_code, 404)                              # nothing set up
        self.staff('web1', 'school-admin')
        self.client.post(reverse('site_settings'), {'headline': 'Learning for life', 'about': 'A great school.', 'show_apply_button': 'on', 'show_news': 'on'})
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)                              # saved but not published
        self.client.force_login(User.objects.get(username='web1'))
        self.client.post(reverse('site_settings'), {'published': 'on', 'headline': 'Learning for life', 'about': 'A great school.', 'show_apply_button': 'on', 'show_news': 'on'})
        self.client.post(reverse('site_news'), {'title': 'Open day', 'body': 'Come and see us', 'date': '2028-02-01', 'published': 'on'})
        self.client.post(reverse('site_news'), {'title': 'Secret draft', 'body': 'hidden', 'date': '2028-02-01'})
        self.client.logout()
        r = self.client.get(url)
        self.assertContains(r, 'Learning for life')
        self.assertContains(r, 'Open day')
        self.assertNotContains(r, 'Secret draft')
        self.assertContains(r, 'Apply for admission')
        self.assertEqual(self.client.get(reverse('public_site', args=['NOPE'])).status_code, 404)

    def test_site_settings_need_permission(self):
        self.staff('web2', 'teacher')
        self.assertIn(self.client.get(reverse('site_settings')).status_code, (302, 403))


class AutomationTests(PlusBase):
    def setUp(self):
        super().setUp()
        self.staff('auto1', 'school-admin')

    def rule(self, **kw):
        with self.ctx():
            return AutomationRule.objects.create(name=kw.pop('name', 'R'), message=kw.pop('message', 'Hello {learner} of {class}'), **kw)

    def test_birthday_rule_sends_once(self):
        today = timezone.localdate()
        with self.ctx():
            Student.objects.filter(pk=self.student.pk).update(date_of_birth=today.replace(year=2015))
        rule = self.rule(trigger='BIRTHDAY', message='Happy birthday {learner}!')
        with self.ctx():
            self.assertEqual(automation.run_rule(rule, today, 'Hillside')[0], 1)
            self.assertEqual(automation.run_rule(rule, today, 'Hillside')[0], 0)          # not twice
            log = AutomationLog.objects.get()
        self.assertEqual(log.message, 'Happy birthday Baraka!')
        self.assertEqual(log.phone, '0700000000')

    def test_fee_balance_rule(self):
        with self.ctx():
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('9000'))
            FeeCharge.objects.create(student=self.other, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('500'))
        rule = self.rule(trigger='FEE_BALANCE', threshold=1000, message='{learner} owes {balance}')
        with self.ctx():
            sent, skipped = automation.run_rule(rule, school_name='Hillside')
            msg = AutomationLog.objects.get().message
        self.assertEqual(sent, 1)
        self.assertEqual(msg, 'Baraka owes KES 9,000')

    def test_absent_days_rule(self):
        d = [date(2028, 3, 1), date(2028, 3, 2), date(2028, 3, 3)]
        with self.ctx():
            for x in d:
                AttendanceRecord.objects.create(student=self.student, date=x, status='ABSENT')
                AttendanceRecord.objects.create(student=self.other, date=x, status='PRESENT' if x != d[1] else 'ABSENT')
        rule = self.rule(trigger='ABSENT_DAYS', threshold=3, message='{learner} missed {days} days')
        with self.ctx():
            self.assertEqual(automation.run_rule(rule, date(2028, 3, 3), 'Hillside')[0], 1)
            self.assertEqual(AutomationLog.objects.get().message, 'Baraka missed 3 days')

    def test_morning_job_runs_every_schools_rules_in_its_own_context(self):
        today = timezone.localdate()
        with self.ctx():
            Student.objects.filter(pk=self.student.pk).update(date_of_birth=today.replace(year=2015))
        self.rule(trigger='BIRTHDAY', message='Happy birthday {learner}!')
        o = self.other_school()
        with self.ctx(o):
            lvl = ClassLevel.objects.create(name='Grade 5', level_type='PRIMARY')
            kid = Student.objects.create(admission_number='R1', first_name='Riverkid', last_name='X', class_level=lvl, date_of_birth=today.replace(year=2014))
            g = Guardian.objects.create(full_name='R Parent', phone='0711111111')
            kid.guardians.add(g)
            AutomationRule.objects.create(name='Their birthdays', trigger='BIRTHDAY', message='Hello {learner}')
        self.assertEqual(automation.run_all_schools(today), 2)
        with self.ctx():
            self.assertEqual(list(AutomationLog.objects.values_list('student__first_name', flat=True)), ['Baraka'])
        with self.ctx(o):
            self.assertEqual(list(AutomationLog.objects.values_list('student__first_name', flat=True)), ['Riverkid'])

    def test_page_creates_runs_and_deletes_rules(self):
        r = self.client.post(reverse('automations_home'), {'name': 'Absent alert', 'trigger': 'ABSENT_DAYS', 'threshold': 3, 'message': 'Hi {learner}', 'repeat_after_days': 7}, follow=True)
        self.assertContains(r, 'Absent alert')
        with self.ctx():
            rule = AutomationRule.objects.get()
        self.assertEqual(self.client.post(reverse('automation_toggle', args=[rule.pk])).status_code, 302)
        self.client.post(reverse('automations_home'), {'action': 'run_all'})
        self.client.post(reverse('automation_delete', args=[rule.pk]))
        with self.ctx():
            self.assertEqual(AutomationRule.objects.count(), 0)


class ElearningTests(PlusBase):
    def test_jitsi_live_class_is_visible_to_the_parent_of_that_class_only(self):
        self.staff('teach1', 'teacher')
        when = (timezone.now() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        r = self.client.post(reverse('live_classes'), {'title': 'Fractions revision', 'class_level': self.level.pk, 'starts_at': when, 'duration_minutes': 40, 'provider': 'JITSI'}, follow=True)
        self.assertContains(r, 'Fractions revision')
        with self.ctx():
            c = LiveClass.objects.get()
            lvl2 = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
            LiveClass.objects.create(title='Grade 8 only', class_level=lvl2, starts_at=timezone.now() + timedelta(days=1), provider='JITSI')
        self.assertTrue(c.join_url.startswith('https://meet.jit.si/ElimuSuite-'))
        self.client.force_login(User.objects.get(username='parent'))
        r = self.client.get(reverse('portal_elearning'))
        self.assertContains(r, 'Fractions revision')
        self.assertContains(r, c.join_url)
        self.assertNotContains(r, 'Grade 8 only')

    def test_other_service_needs_a_link(self):
        self.staff('teach2', 'teacher')
        when = (timezone.now() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        r = self.client.post(reverse('live_classes'), {'title': 'Zoom lesson', 'class_level': self.level.pk, 'starts_at': when, 'duration_minutes': 30, 'provider': 'ZOOM'})
        self.assertContains(r, 'Paste the meeting link')
        r = self.client.post(reverse('live_classes'), {'title': 'Zoom lesson', 'class_level': self.level.pk, 'starts_at': when, 'duration_minutes': 30, 'provider': 'ZOOM', 'join_url': 'https://zoom.us/j/123'}, follow=True)
        self.assertContains(r, 'https://zoom.us/j/123')

    def test_materials_files_are_only_for_staff_and_the_class(self):
        self.staff('teach3', 'teacher')
        f = SimpleUploadedFile('notes.pdf', b'%PDF-1.4 notes', content_type='application/pdf')
        self.client.post(reverse('materials'), {'title': 'Algebra notes', 'kind': 'DOCUMENT', 'class_level': self.level.pk, 'file': f}, follow=True)
        self.client.post(reverse('materials'), {'title': 'Intro video', 'kind': 'VIDEO', 'class_level': self.level.pk, 'url': 'https://youtu.be/abc'})
        with self.ctx():
            mat = LearningMaterial.objects.get(title='Algebra notes')
            lvl2 = ClassLevel.objects.create(name='Grade 9', level_type='JUNIOR')
            other = LearningMaterial.objects.create(title='Grade 9 notes', kind='NOTES', class_level=lvl2, notes='secret')
        self.client.force_login(User.objects.get(username='parent'))
        self.assertEqual(self.client.get(reverse('material_file', args=[mat.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('material_view', args=[other.pk])).status_code, 404)
        r = self.client.get(reverse('portal_elearning'))
        self.assertContains(r, 'Algebra notes')
        self.assertContains(r, 'https://youtu.be/abc')
        self.assertNotContains(r, 'Grade 9 notes')
        self.client.logout()
        self.assertEqual(self.client.get(reverse('material_file', args=[mat.pk])).status_code, 404)

    def test_material_needs_its_content(self):
        self.staff('teach4', 'teacher')
        r = self.client.post(reverse('materials'), {'title': 'Video', 'kind': 'VIDEO', 'class_level': self.level.pk})
        self.assertContains(r, 'Paste the link')


class HeatmapAndAskTests(PlusBase):
    def test_heatmap_shows_stream_by_subject_means(self):
        self.staff('an1', 'school-admin')
        with self.ctx():
            eng = Subject.objects.create(name='English')
            eng.class_level.add(self.level)
            west = self.stream.__class__.objects.create(name='West', class_level=self.level)
            w = Student.objects.create(admission_number='W1', first_name='Wanjiru', last_name='K', class_level=self.level, stream=west)
            Mark.objects.create(examination=self.exam, student=w, subject=eng, score=Decimal('20'))
        r = self.client.get(reverse('analytics_heatmap') + f'?exam={self.exam.pk}')
        self.assertContains(r, 'Mathematics')
        self.assertContains(r, 'English')
        self.assertContains(r, 'East')
        self.assertContains(r, '80')            # 40/50
        self.assertContains(r, '40')            # 20/50
        self.assertContains(r, 'Weakest subjects per stream')

    def test_ask_answers_and_respects_roles(self):
        self.staff('ask1', 'school-admin')
        r = self.client.get(reverse('ask') + '?q=How many learners are in Grade 7?')
        self.assertContains(r, '2 active learners in Grade 7')
        self.assertContains(self.client.get(reverse('ask') + '?q=Attendance today'), 'No register has been taken yet today')
        self.assertContains(self.client.get(reverse('ask') + '?q=find baraka'), 'Baraka Mutua')
        r = self.client.get(reverse('ask') + '?q=Who owes the most fees?')
        self.assertContains(r, 'Not available to your role')          # the school administrator has no finance access
        self.client.logout()
        self.staff('bursar1', 'bursar')
        with self.ctx():
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('9000'))
        r = self.client.get(reverse('ask') + '?q=Who owes the most fees?')
        self.assertContains(r, 'Baraka Mutua')
        self.assertContains(r, 'KES 9,000')
        r = self.client.get(reverse('ask') + '?q=balance of Baraka Mutua')
        self.assertContains(r, 'KES 9,000')
        self.assertContains(self.client.get(reverse('ask') + '?q=blah blah zzz'), 'I did not understand')


class KpiTests(PlusBase):
    def test_performance_compares_with_previous_term(self):
        with self.ctx():
            # Term 1 (Jan 5 - Apr 4): 1 of 2 present = 50%. Term 2 (Apr 26 - Aug 1): 3 of 4 present = 75%.
            AttendanceRecord.objects.filter(date__lt=date(2028, 4, 5)).delete()
            AttendanceRecord.objects.create(student=self.student, date=date(2028, 1, 10), status='PRESENT')
            AttendanceRecord.objects.create(student=self.student, date=date(2028, 1, 11), status='ABSENT')
            for i, st in enumerate(['PRESENT', 'PRESENT', 'PRESENT', 'ABSENT']):
                AttendanceRecord.objects.create(student=self.student, date=date(2028, 5, 2 + i), status=st)
            Student.objects.filter(pk=self.other.pk).update(admission_date=date(2028, 5, 3))
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term2, fee_item=item, amount=Decimal('10000'))
            Payment.objects.create(student=self.student, term=self.term, receipt_number='A', amount=Decimal('5000'), payment_date=date(2028, 2, 1))
            Payment.objects.create(student=self.student, term=self.term2, receipt_number='B', amount=Decimal('8000'), payment_date=date(2028, 5, 5))
            perf = kpis.performance(date(2028, 5, 10), with_finance=True)
        self.assertEqual((perf['term'], perf['previous']), ('Term 2', 'Term 1'))
        cards = {c['label'].split(' ·')[0]: c for c in perf['cards']}
        self.assertEqual(cards['Fees collected']['value'], 'KES 8,000')
        self.assertIn('+60.0% vs Term 1', cards['Fees collected']['sub'])
        self.assertEqual(cards['Collection rate']['value'], '80.0%')
        self.assertEqual(cards['Learner attendance']['value'], '75.0%')
        self.assertIn('+25.0 pts vs Term 1', cards['Learner attendance']['sub'])
        self.assertEqual(cards['Learner attendance']['tone'], 'ok')
        self.assertEqual(cards['New admissions']['value'], '1')
        with self.ctx():
            self.assertNotIn('Fees collected', [c['label'] for c in kpis.performance(date(2028, 5, 10), with_finance=False)['cards']])

    def test_registers_missing_alert(self):
        with self.ctx():
            AttendanceRecord.objects.filter(date=date(2028, 1, 10)).delete()
            monday = date(2028, 1, 10)                         # a Monday
            late = datetime(2028, 1, 10, 10, 0)
            self.assertEqual(kpis.registers_missing(monday, late), ['Grade 7 East'])
            AttendanceRecord.objects.create(student=self.student, date=monday, status='PRESENT')
            self.assertEqual(kpis.registers_missing(monday, late), [])
            self.assertEqual(kpis.registers_missing(date(2028, 1, 15), late), [])       # Saturday
            self.assertEqual(kpis.registers_missing(date(2028, 1, 17), datetime(2028, 1, 17, 7, 0)), [])   # too early

    def test_dashboard_renders_with_the_panel_and_alert(self):
        self.staff('dash9', 'bursar')
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)
        self.staff('dash10', 'school-admin')
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Performance')
        self.assertContains(r, 'Ask')


class PayrollReturnTests(PlusBase):
    def test_return_files(self):
        self.staff('pay1', 'bursar')
        with self.ctx():
            staff = StaffMember.objects.create(full_name='Mary Wanjiku Kamau', staff_number='T9')
            prof = PayProfile.objects.create(staff=staff, category='TEACHING', basic_salary=Decimal('100000'), kra_pin='A001234567Z', nssf_number='N123', shif_number='S456', id_number='12345678')
            run = PayrollRun.objects.create(year=2028, month=3)
            Payslip.objects.create(run=run, profile=prof, basic=Decimal('100000'), gross=Decimal('100000'), nssf=Decimal('6000'), shif=Decimal('2750'), housing_levy=Decimal('1500'),
                                   taxable_pay=Decimal('89750'), tax_before_relief=Decimal('21708.35'), relief=Decimal('2400'), paye=Decimal('19308.35'), employer_nssf=Decimal('6000'),
                                   employer_housing_levy=Decimal('1500'), total_deductions=Decimal('29558.35'), net=Decimal('70441.65'))
        for kind, needle in (('p10', '19308.35'), ('nssf', 'Kamau'), ('shif', '2750.00'), ('ahl', '3000.00')):
            r = self.client.get(reverse('payroll_export', args=[run.pk, kind]))
            self.assertEqual(r.status_code, 200, kind)
            body = r.content.decode()
            self.assertEqual(r['Content-Type'], 'text/csv')
            self.assertIn(needle, body, kind)
            self.assertEqual(body.count('\n'), 2, kind)       # header + one learner
        nssf = self.client.get(reverse('payroll_export', args=[run.pk, 'nssf'])).content.decode().splitlines()[1].split(',')
        self.assertEqual(nssf[1:3], ['Kamau', 'Mary Wanjiku'])
        self.assertContains(self.client.get(reverse('payroll_run', args=[run.pk])), 'P10 (PAYE)')
