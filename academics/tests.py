from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from school.access_control import ensure_default_roles
from school.models import (
    SchoolProfile, SchoolMembership, SchoolRole, AcademicYear, Term, ClassLevel, Stream, Subject,
    Student, Guardian, Examination, Mark, AttendanceRecord,
)
from school.tenant import set_current_school_id, reset_current_school_id
from .models import ReportCard, OnlineExam, Question, ExamAttempt, level_for_percentage, CORE_COMPETENCIES, CORE_VALUES

User = get_user_model()
PW = 'SafeTestPassword!2026'


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = SchoolProfile.objects.create(name='Hillside Academy', status='ACTIVE', payment_status='VERIFIED')
        ensure_default_roles(cls.school)
        token = set_current_school_id(cls.school.pk)
        try:
            cls.year = AcademicYear.objects.create(name='2028', start_date=date(2028, 1, 1), end_date=date(2028, 12, 31), is_current=True)
            cls.term = Term.objects.create(academic_year=cls.year, name='Term 1', start_date=date(2028, 1, 5), end_date=date(2028, 4, 4), is_current=True)
            cls.term2 = Term.objects.create(academic_year=cls.year, name='Term 2', start_date=date(2028, 4, 26), end_date=date(2028, 8, 1))
            cls.level = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
            cls.stream = Stream.objects.create(name='East', class_level=cls.level)
            cls.maths = Subject.objects.create(name='Mathematics')
            cls.maths.class_level.add(cls.level)
            cls.student_user = User.objects.create_user('baraka', password=PW)
            cls.student = Student.objects.create(admission_number='ADM/2026/0150', first_name='Baraka', last_name='Mutua',
                                                 class_level=cls.level, stream=cls.stream, user=cls.student_user)
            cls.other = Student.objects.create(admission_number='ADM/2026/0151', first_name='Amina', last_name='Otieno',
                                               class_level=cls.level, stream=cls.stream)
            cls.parent_user = User.objects.create_user('parent', password=PW)
            g = Guardian.objects.create(full_name='Mary Mutua', phone='0700000000', user=cls.parent_user)
            cls.student.guardians.add(g)
            cls.exam = Examination.objects.create(name='Opener', academic_year=cls.year, term=cls.term, class_level=cls.level, maximum_marks=50)
            Mark.objects.create(examination=cls.exam, student=cls.student, subject=cls.maths, score=Decimal('40'))
            AttendanceRecord.objects.create(student=cls.student, date=date(2028, 1, 10), status='PRESENT')
            AttendanceRecord.objects.create(student=cls.student, date=date(2028, 1, 11), status='ABSENT')
        finally:
            reset_current_school_id(token)

    def staff(self, username, role):
        user = User.objects.create_user(username, password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=self.school, user=user)
        m.roles.add(SchoolRole.objects.get(school=self.school, code=role))
        self.client.force_login(user)
        return user

    def fill_card(self, card):
        data = {'action': 'save', 'class_teacher_remark': 'Hardworking learner.', f'area_{self.maths.pk}': 'Good progress'}
        data.update({f'competency_{c}': 'ME1' for c, _ in CORE_COMPETENCIES})
        data.update({f'value_{c}': 'EE2' for c, _ in CORE_VALUES})
        return data


class ReportCardTests(Base):
    def test_rubric_mapping(self):
        self.assertEqual(level_for_percentage(95), 'EE1')
        self.assertEqual(level_for_percentage(80), 'EE2')
        self.assertEqual(level_for_percentage(61), 'ME1')
        self.assertEqual(level_for_percentage(58), 'ME2')
        self.assertEqual(level_for_percentage(40.9), 'AE1')
        self.assertEqual(level_for_percentage(5), 'BE2')

    def test_generate_edit_review_and_publish_flow(self):
        self.staff('teacher1', 'teacher')
        r = self.client.post(reverse('report_card_generate'), {'term': self.term.pk, 'class_level': self.level.pk, 'stream': self.stream.pk})
        self.assertEqual(r.status_code, 302)
        card = ReportCard.all_objects.get(student=self.student, term=self.term)
        page = self.client.get(reverse('report_card_edit', args=[card.pk]))
        self.assertContains(page, 'Still missing')
        self.assertContains(page, 'Core competencies not all rated')
        self.assertContains(page, '80.0%')  # 40/50 → EE2
        # Teacher cannot publish
        self.assertEqual(self.client.post(reverse('report_card_edit', args=[card.pk]), {**self.fill_card(card), 'action': 'publish'}).status_code, 403)
        self.client.post(reverse('report_card_edit', args=[card.pk]), {**self.fill_card(card), 'action': 'review'})
        card.refresh_from_db()
        self.assertEqual(card.status, 'REVIEW')
        # Principal publishes
        self.client.logout()
        self.staff('principal1', 'principal')
        self.client.post(reverse('report_card_edit', args=[card.pk]), {**self.fill_card(card), 'action': 'publish', 'head_teacher_remark': 'Well done.'})
        card.refresh_from_db()
        self.assertEqual(card.status, 'PUBLISHED')
        self.assertEqual(card.snapshot['learning_areas'][0]['level'], 'EE2')
        self.assertEqual(card.snapshot['attendance']['present'], 1)
        # Locked: edits rejected
        self.client.post(reverse('report_card_edit', args=[card.pk]), {**self.fill_card(card), 'class_teacher_remark': 'Changed'})
        card.refresh_from_db()
        self.assertEqual(card.class_teacher_remark, 'Hardworking learner.')

    def test_publish_blocked_when_incomplete(self):
        self.staff('principal2', 'principal')
        token = set_current_school_id(self.school.pk)
        card = ReportCard.objects.create(student=self.other, term=self.term, class_level=self.level, stream=self.stream)
        reset_current_school_id(token)
        self.client.post(reverse('report_card_edit', args=[card.pk]), {'action': 'publish'})
        card.refresh_from_db()
        self.assertEqual(card.status, 'DRAFT')

    def test_pdf_and_public_verification(self):
        self.staff('principal3', 'principal')
        token = set_current_school_id(self.school.pk)
        card = ReportCard.objects.create(student=self.student, term=self.term, class_level=self.level, stream=self.stream)
        reset_current_school_id(token)
        pdf = self.client.get(reverse('report_card_pdf', args=[card.pk]))
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.client.post(reverse('report_card_edit', args=[card.pk]), {**self.fill_card(card), 'action': 'publish'})
        card.refresh_from_db()
        self.client.logout()
        ok = self.client.get(reverse('report_card_verify', args=[card.verification_code]))
        self.assertContains(ok, 'Genuine report card')
        self.assertContains(ok, 'Baraka')
        self.assertContains(self.client.get(reverse('report_card_verify', args=['NOTREAL123'])), 'Not verified')

    def test_parent_sees_only_published_cards_of_own_child(self):
        token = set_current_school_id(self.school.pk)
        draft = ReportCard.objects.create(student=self.student, term=self.term2, class_level=self.level)
        other_card = ReportCard.objects.create(student=self.other, term=self.term, class_level=self.level, status='PUBLISHED', snapshot={'x': 1})
        reset_current_school_id(token)
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('portal_report_card_pdf', args=[draft.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('portal_report_card_pdf', args=[other_card.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('report_card_list')).status_code, 403)

    def test_other_school_cannot_open_card(self):
        token = set_current_school_id(self.school.pk)
        card = ReportCard.objects.create(student=self.student, term=self.term, class_level=self.level)
        reset_current_school_id(token)
        other_school = SchoolProfile.objects.create(name='Other', status='ACTIVE')
        ensure_default_roles(other_school)
        user = User.objects.create_user('intruder', password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=other_school, user=user)
        m.roles.add(SchoolRole.objects.get(school=other_school, code='principal'))
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('report_card_edit', args=[card.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('report_card_pdf', args=[card.pk])).status_code, 404)


class OnlineExamTests(Base):
    def make_exam(self, **kw):
        token = set_current_school_id(self.school.pk)
        try:
            exam = OnlineExam.objects.create(title='Maths check', class_level=self.level, subject=self.maths, status='OPEN', **kw)
            Question.objects.create(exam=exam, order=1, kind='SINGLE', text='Place value of 6 in 3,694,205?',
                                    options=['Thousands', 'Ten thousands', 'Hundred thousands', 'Millions'], correct=[2], marks=2)
            Question.objects.create(exam=exam, order=2, kind='NUMBER', text='7 x 8', correct=[56], marks=1)
            Question.objects.create(exam=exam, order=3, kind='ESSAY', text='Explain rounding.', marks=3)
        finally:
            reset_current_school_id(token)
        return exam

    def test_teacher_builds_exam_with_question_form_and_json(self):
        self.staff('t_exam', 'teacher')
        r = self.client.post(reverse('exam_create'), {'form': 'exam', 'title': 'Sample', 'class_level': self.level.pk,
                                                       'subject': self.maths.pk, 'time_allowed': 40, 'show_answers_after': 'on'})
        exam = OnlineExam.all_objects.get(title='Sample')
        self.assertRedirects(r, reverse('exam_edit', args=[exam.pk]))
        self.client.post(reverse('question_create', args=[exam.pk]), {'kind': 'SINGLE', 'text': '2+2?', 'options_text': '3\n4\n5', 'correct_text': '2', 'marks': '1'})
        q = exam.questions.get()
        self.assertEqual(q.correct, [1])
        self.client.post(reverse('exam_json_import', args=[exam.pk]), {'mode': 'append', 'json': '{"questions":[{"type":"TRUE_FALSE","text":"Sky is blue","correct":[0],"marks":1}]}'})
        self.assertEqual(exam.questions.count(), 2)
        bad = self.client.post(reverse('exam_json_import', args=[exam.pk]), {'mode': 'append', 'json': '{"questions":[{"type":"SINGLE","text":"x","options":["a","b"],"correct":[7]}]}'}, follow=True)
        self.assertContains(bad, 'Could not import JSON')
        self.assertEqual(exam.questions.count(), 2)
        self.assertContains(self.client.get(reverse('exam_edit', args=[exam.pk]) + '?tab=preview'), 'Sky is blue')

    def test_learner_sits_exam_auto_marks_and_teacher_marks_essay(self):
        exam = self.make_exam(linked_examination=self.exam)
        q1, q2, q3 = exam.questions.all()
        self.client.force_login(self.student_user)
        r = self.client.post(reverse('learner_exam_start', args=[exam.pk]))
        attempt = ExamAttempt.all_objects.get(exam=exam, student=self.student)
        self.assertRedirects(r, reverse('learner_exam_take', args=[attempt.pk]))
        self.assertContains(self.client.get(reverse('learner_exam_take', args=[attempt.pk])), 'Place value')
        self.client.post(reverse('learner_exam_take', args=[attempt.pk]), {'action': 'autosave', f'seen_{q1.pk}': '1', f'q_{q1.pk}': '2'})
        self.client.post(reverse('learner_exam_take', args=[attempt.pk]), {'action': 'submit', f'seen_{q2.pk}': '1', f'q_{q2.pk}': '56',
                                                                         f'seen_{q3.pk}': '1', f'q_{q3.pk}': 'Rounding means...'})
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'SUBMITTED')
        self.assertEqual(attempt.score, Decimal('3'))  # autosaved q1 kept (2) + q2 (1)
        # Second sitting not allowed for an official exam
        self.client.post(reverse('learner_exam_start', args=[exam.pk]))
        self.assertEqual(ExamAttempt.all_objects.filter(exam=exam).count(), 1)
        # Other learner cannot see the attempt
        self.client.logout()
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('learner_exam_result', args=[attempt.pk])).status_code, 200)  # parent of Baraka
        # Teacher marks essay
        self.client.logout()
        self.staff('t_mark', 'teacher')
        ans = attempt.answers.get(question=q3)
        self.client.post(reverse('attempt_mark', args=[attempt.pk]), {f'award_{ans.pk}': '2', f'feedback_{ans.pk}': 'Good'})
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'MARKED')
        self.assertEqual(attempt.score, Decimal('5'))
        mark = Mark.all_objects.get(examination=self.exam, student=self.student, subject=self.maths)
        self.assertEqual(mark.score, Decimal('41.67'))  # 5/6 of 50
        bad = self.client.post(reverse('attempt_mark', args=[attempt.pk]), {f'award_{ans.pk}': '9'}, follow=True)
        self.assertContains(bad, 'marks must be between')

    def test_practice_exam_allows_repeat_and_timer_expiry_autosubmits(self):
        exam = self.make_exam(is_practice=True, time_allowed=1)
        self.client.force_login(self.student_user)
        self.client.post(reverse('learner_exam_start', args=[exam.pk]))
        attempt = ExamAttempt.all_objects.get(exam=exam)
        ExamAttempt.all_objects.filter(pk=attempt.pk).update(started_at=timezone.now() - timedelta(minutes=5))
        r = self.client.get(reverse('learner_exam_take', args=[attempt.pk]))
        self.assertRedirects(r, reverse('learner_exam_result', args=[attempt.pk]))
        attempt.refresh_from_db()
        self.assertTrue(attempt.auto_submitted)
        self.client.post(reverse('learner_exam_start', args=[exam.pk]))
        self.assertEqual(ExamAttempt.all_objects.filter(exam=exam).count(), 2)

    def test_learner_cannot_open_another_learners_attempt_or_staff_pages(self):
        exam = self.make_exam()
        token = set_current_school_id(self.school.pk)
        attempt = ExamAttempt.objects.create(exam=exam, student=self.other)
        reset_current_school_id(token)
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(reverse('learner_exam_take', args=[attempt.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('exam_list')).status_code, 403)

    def test_closed_or_draft_exam_cannot_be_started(self):
        exam = self.make_exam()
        OnlineExam.all_objects.filter(pk=exam.pk).update(status='CLOSED')
        self.client.force_login(self.student_user)
        self.client.post(reverse('learner_exam_start', args=[exam.pk]))
        self.assertFalse(ExamAttempt.all_objects.filter(exam=exam).exists())


class WorkspaceTests(Base):
    def test_people_search_respects_permissions_and_school(self):
        self.staff('search_t', 'teacher')
        data = self.client.get(reverse('people_search') + '?q=Bara').json()
        self.assertEqual(data['results'][0]['title'], 'Baraka Mutua')
        self.client.logout()
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('people_search') + '?q=Bara').json()['results'], [])

    def test_new_layout_renders_grouped_sidebar(self):
        self.staff('layout_admin', 'school-admin')
        page = self.client.get(reverse('dashboard'))
        self.assertContains(page, 'Report cards')
        self.assertContains(page, 'Online exams')
        self.assertContains(page, 'Search learners, admission numbers, people')
        self.assertNotContains(page, '>Payments<')  # school admin has no finance access


class PermissionBoundaryTests(Base):
    def test_bursar_and_librarian_cannot_open_report_cards_or_exams(self):
        for role in ('bursar', 'librarian'):
            self.staff(f'pb_{role}', role)
            self.assertEqual(self.client.get(reverse('report_card_list')).status_code, 403)
            self.assertEqual(self.client.get(reverse('exam_list')).status_code, 403)
            self.client.logout()

    def test_every_new_permission_is_known(self):
        from school.access_control import ROLE_SPECS, PERMISSION_MAP
        for code, (_name, perms) in ROLE_SPECS.items():
            unknown = set(perms) - set(PERMISSION_MAP)
            self.assertFalse(unknown, f'{code} has unknown permissions {unknown}')
