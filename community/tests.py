from datetime import date, timedelta, datetime
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from academics.tests import Base, PW
from school.models import Student, StaffMember, SchoolMembership, SchoolRole, Guardian
from school.tenant import set_current_school_id, reset_current_school_id
from .models import AdmissionApplication, LeaveType, LeaveRequest, Conversation, Facility, FacilityBooking, SchoolEvent

User = get_user_model()


class CommunityTests(Base):
    def staff_with_record(self, username, role):
        user = self.staff(username, role)
        token = set_current_school_id(self.school.pk)
        StaffMember.objects.create(full_name=username.title(), staff_number=username.upper(), role=role, user=user)
        reset_current_school_id(token)
        return user

    def test_public_application_and_enrolment(self):
        r = self.client.post(reverse('public_apply', args=[self.school.pk]), {
            'first_name': 'Neema', 'last_name': 'Chege', 'class_applied': self.level.pk, 'guardian_name': 'Ann Chege',
            'guardian_phone': '0712 345 678', 'birth_certificate': SimpleUploadedFile('bc.pdf', b'%PDF-1.4 test', content_type='application/pdf')})
        self.assertContains(r, 'Application received')
        app = AdmissionApplication.all_objects.get(first_name='Neema')
        self.assertTrue(app.reference.startswith('APP-'))
        self.assertEqual(app.guardian_phone, '0712345678')
        bad = self.client.post(reverse('public_apply', args=[self.school.pk]), {'first_name': 'X', 'last_name': 'Y', 'class_applied': self.level.pk,
                                                                               'guardian_name': 'Z', 'guardian_phone': '0700000000',
                                                                               'birth_certificate': SimpleUploadedFile('x.exe', b'MZ')})
        self.assertContains(bad, 'Allowed files')
        self.assertEqual(self.client.get(reverse('admission_list')).status_code, 302)  # login required
        self.staff('adm_admin', 'school-admin')
        self.assertContains(self.client.get(reverse('admission_list')), 'Neema')
        self.assertEqual(self.client.get(reverse('admission_file', args=[app.pk, 'birth'])).status_code, 200)
        r = self.client.post(reverse('admission_action', args=[app.pk]), {'action': 'enrol', 'stream': self.stream.pk})
        app.refresh_from_db()
        self.assertEqual(app.status, 'ENROLLED')
        student = app.enrolled_student
        self.assertEqual(student.stream, self.stream)
        self.assertEqual(student.guardians.first().phone, '0712345678')

    def test_public_form_rejects_class_from_another_school(self):
        from school.models import SchoolProfile, ClassLevel
        other = SchoolProfile.objects.create(name='Other', status='ACTIVE')
        token = set_current_school_id(other.pk)
        foreign = ClassLevel.objects.create(name='Grade 9')
        reset_current_school_id(token)
        r = self.client.post(reverse('public_apply', args=[self.school.pk]), {'first_name': 'A', 'last_name': 'B', 'class_applied': foreign.pk,
                                                                             'guardian_name': 'C', 'guardian_phone': '0711111111'})
        self.assertNotContains(r, 'Application received')
        self.assertFalse(AdmissionApplication.all_objects.filter(first_name='A').exists())

    def test_leave_request_balance_and_approval_rules(self):
        teacher = self.staff_with_record('leave_t', 'teacher')
        token = set_current_school_id(self.school.pk)
        annual = LeaveType.objects.create(name='Annual leave', days_per_year=30)
        reset_current_school_id(token)
        mon = date(2028, 3, 6)
        r = self.client.post(reverse('leave_list'), {'form': 'request', 'leave_type': annual.pk, 'start_date': mon, 'end_date': mon + timedelta(days=6), 'reason': 'Family'})
        leave = LeaveRequest.all_objects.get(staff__user=teacher)
        self.assertEqual(leave.days, 5)
        clash = self.client.post(reverse('leave_list'), {'form': 'request', 'leave_type': annual.pk, 'start_date': mon + timedelta(days=2), 'end_date': mon + timedelta(days=3)})
        self.assertContains(clash, 'already have leave')
        self.assertEqual(self.client.post(reverse('leave_decide', args=[leave.pk]), {'decision': 'APPROVED'}).status_code, 403)
        self.client.logout()
        self.staff_with_record('leave_p', 'principal')
        self.client.post(reverse('leave_decide', args=[leave.pk]), {'decision': 'APPROVED'})
        leave.refresh_from_db()
        self.assertEqual(leave.status, 'APPROVED')

    def test_messages_are_private_to_participants(self):
        a = self.staff('msg_a', 'teacher')
        b = User.objects.create_user('msg_b', password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=self.school, user=b)
        m.roles.add(SchoolRole.objects.get(school=self.school, code='teacher'))
        self.client.post(reverse('message_new'), {'to': [b.pk], 'subject': 'Timetable', 'body': 'Can we swap Tuesday?'})
        conv = Conversation.all_objects.get(subject='Timetable')
        self.client.logout()
        self.client.force_login(b)
        self.assertContains(self.client.get(reverse('message_inbox')), 'Timetable')
        self.client.post(reverse('message_thread', args=[conv.pk]), {'body': 'Yes'})
        self.assertEqual(conv.messages.count(), 2)
        self.client.logout()
        self.staff('msg_c', 'teacher')
        self.assertEqual(self.client.get(reverse('message_thread', args=[conv.pk])).status_code, 404)

    def test_parent_can_message_staff_only(self):
        teacher = self.staff('msg_teacher', 'teacher')
        self.client.logout()
        self.client.force_login(self.parent_user)
        page = self.client.get(reverse('message_new'))
        self.assertContains(page, 'msg_teacher')
        self.client.post(reverse('message_new'), {'to': [self.student_user.pk], 'subject': 'x', 'body': 'y'})
        self.assertFalse(Conversation.all_objects.filter(subject='x').exists())

    def test_facility_booking_prevents_clash(self):
        self.staff('fac_admin', 'school-admin')
        self.client.post(reverse('facility_list'), {'form': 'facility', 'name': 'Science lab', 'kind': 'LAB', 'bookable': 'on', 'condition': 'GOOD'})
        lab = Facility.all_objects.get(name='Science lab')
        self.client.post(reverse('facility_list'), {'form': 'booking', 'facility': lab.pk, 'title': 'Chemistry practical', 'start': '2028-03-07T08:00', 'end': '2028-03-07T10:00'})
        clash = self.client.post(reverse('facility_list'), {'form': 'booking', 'facility': lab.pk, 'title': 'Biology', 'start': '2028-03-07T09:00', 'end': '2028-03-07T11:00'})
        self.assertContains(clash, 'Already booked')
        self.assertEqual(FacilityBooking.all_objects.filter(facility=lab).count(), 1)

    def test_calendar_shows_events_and_term_dates_by_audience(self):
        self.staff('cal_admin', 'school-admin')
        self.client.post(reverse('calendar_home'), {'title': 'Staff meeting', 'kind': 'MEETING', 'audience': 'STAFF', 'start_date': '2028-01-12'})
        self.client.post(reverse('calendar_home'), {'title': 'Sports day', 'kind': 'SPORTS', 'audience': 'ALL', 'start_date': '2028-01-19'})
        page = self.client.get(reverse('calendar_home') + '?y=2028&m=1')
        self.assertContains(page, 'Staff meeting')
        self.assertContains(page, 'Term 1 opens')
        self.client.logout()
        self.client.force_login(self.parent_user)
        page = self.client.get(reverse('calendar_home') + '?y=2028&m=1')
        self.assertContains(page, 'Sports day')
        self.assertNotContains(page, 'Staff meeting')


class TeachingTests(Base):
    def test_lesson_plan_submit_and_review(self):
        teacher = self.staff('lp_t', 'teacher')
        token = set_current_school_id(self.school.pk)
        StaffMember.objects.create(full_name='LP Teacher', staff_number='LP1', role='Teacher', user=teacher)
        reset_current_school_id(token)
        self.client.post(reverse('lessonplan_create'), {'subject': self.maths.pk, 'class_level': self.level.pk, 'lesson_date': '2028-02-01',
                                                         'duration_minutes': 40, 'title': 'Place value', 'learning_outcomes': 'Identify place value', 'action': 'submit'})
        from academics.models import LessonPlan
        plan = LessonPlan.all_objects.get(title='Place value')
        self.assertEqual(plan.status, 'SUBMITTED')
        self.client.logout()
        self.staff('lp_p', 'principal')
        self.assertContains(self.client.get(reverse('lessonplan_list') + '?scope=review'), 'Place value')
        self.client.post(reverse('lessonplan_detail', args=[plan.pk]), {'action': 'approve', 'comment': 'Good'})
        plan.refresh_from_db()
        self.assertEqual(plan.status, 'APPROVED')

    def test_classwork_set_submit_and_mark(self):
        self.staff('cw_t', 'teacher')
        self.client.post(reverse('classwork_list'), {'title': 'Fractions sheet', 'kind': 'HOMEWORK', 'subject': self.maths.pk, 'class_level': self.level.pk,
                                                      'instructions': 'Do questions 1-10', 'max_marks': '10', 'accepts_submissions': 'on'})
        from academics.models import ClassWork, ClassWorkSubmission
        work = ClassWork.all_objects.get(title='Fractions sheet')
        self.client.logout()
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse('portal_classwork')), 'Fractions sheet')
        self.client.post(reverse('portal_classwork_submit', args=[work.pk]), {'text': 'My answers',
                                                                             'attachment': SimpleUploadedFile('answers.pdf', b'%PDF-1.4', content_type='application/pdf')})
        sub = ClassWorkSubmission.all_objects.get(work=work)
        self.assertEqual(self.client.get(reverse('submission_file', args=[sub.pk])).status_code, 200)
        self.client.logout()
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('submission_file', args=[sub.pk])).status_code, 200)  # own child
        self.client.logout()
        self.staff('cw_t2', 'teacher')
        self.client.post(reverse('classwork_detail', args=[work.pk]), {f'score_{self.student.pk}': '8', f'feedback_{self.student.pk}': 'Well done'})
        sub.refresh_from_db()
        self.assertEqual(sub.score, 8)
        r = self.client.post(reverse('classwork_detail', args=[work.pk]), {f'score_{self.student.pk}': '12'}, follow=True)
        self.assertContains(r, 'score must be between')

    def test_curriculum_csv_import(self):
        self.staff('cur_admin', 'school-admin')
        csv_bytes = b'learning_area,class,strand,sub_strand,outcome_code,outcome,lessons\nMathematics,Grade 7,Numbers,Whole numbers,1.1a,Use place value,4\nMathematics,Grade 9,Numbers,x,1,y,1\n'
        r = self.client.post(reverse('curriculum_import'), {'file': SimpleUploadedFile('c.csv', csv_bytes)}, follow=True)
        self.assertContains(r, 'Imported 1 learning outcome')
        self.assertContains(r, 'skipped')
        self.assertContains(self.client.get(reverse('curriculum_home')), 'Use place value')
