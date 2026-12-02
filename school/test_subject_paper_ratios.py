from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .access_control import ensure_default_roles
from .models import (
    AcademicYear, ClassLevel, Examination, Mark, PaperMark, SchoolMembership,
    SchoolProfile, SchoolRole, Student, Subject, SubjectPaper, Term,
)
from .tenant import set_current_school_id, reset_current_school_id

User = get_user_model()


class SubjectPaperRatioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = SchoolProfile.objects.create(
            name='Paper Ratio Test School', school_type='COMPREHENSIVE', status='ACTIVE'
        )
        ensure_default_roles(cls.school)

    def make_user(self, username, role_code):
        user = User.objects.create_user(
            username=username, password='SafeTestPassword!2026', is_staff=True
        )
        membership = SchoolMembership.objects.create(school=self.school, user=user, is_active=True)
        membership.roles.add(SchoolRole.objects.get(school=self.school, code=role_code))
        return user

    def test_subject_paper_ratio_screen_is_accessible_to_exam_officer(self):
        user = self.make_user('paper_ratio_officer', 'examination-officer')
        self.client.force_login(user)
        response = self.client.get(reverse('subject_paper_ratio_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Subject Paper Ratios')
        self.assertContains(response, 'Paper Out Of')

    def test_teacher_cannot_manage_subject_paper_ratios(self):
        user = self.make_user('paper_ratio_teacher', 'teacher')
        self.client.force_login(user)
        response = self.client.get(reverse('subject_paper_ratio_list'))
        self.assertEqual(response.status_code, 403)

    def test_ratio_weighted_paper_scores_create_aggregate_mark(self):
        token = set_current_school_id(self.school.pk)
        try:
            level = ClassLevel.objects.create(school=self.school, name='Grade 10', level_type='SENIOR')
            year = AcademicYear.objects.create(
                school=self.school, name='2026', start_date=date(2026, 1, 1), end_date=date(2026, 12, 31)
            )
            term = Term.objects.create(
                school=self.school, academic_year=year, name='Term 1',
                start_date=date(2026, 1, 1), end_date=date(2026, 4, 30)
            )
            subject = Subject.objects.create(school=self.school, name='English', code='ENG')
            subject.class_level.add(level)
            student = Student.objects.create(
                school=self.school, admission_number='PAPER-001', first_name='Amina',
                last_name='Test', class_level=level, status='ACTIVE'
            )
            exam = Examination.objects.create(
                school=self.school, name='Opener', academic_year=year, term=term,
                class_level=level, maximum_marks=100, scoring_mode='PAPERS'
            )
            papers = [
                SubjectPaper.objects.create(school=self.school, subject=subject, name='Paper 1', maximum_marks=60, ratio=Decimal('3')),
                SubjectPaper.objects.create(school=self.school, subject=subject, name='Paper 2', maximum_marks=80, ratio=Decimal('4')),
                SubjectPaper.objects.create(school=self.school, subject=subject, name='Paper 3', maximum_marks=80, ratio=Decimal('4')),
            ]
        finally:
            reset_current_school_id(token)

        user = self.make_user('paper_ratio_marks_officer', 'examination-officer')
        self.client.force_login(user)
        payload = {'subject': str(subject.pk)}
        for paper, score in zip(papers, ('30', '40', '40')):
            payload[f'paper_{paper.pk}_{student.pk}'] = score
        response = self.client.post(reverse('examination_marks', args=[exam.pk]), payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PaperMark.objects.filter(examination=exam, student=student).count(), 3)
        combined = Mark.objects.get(examination=exam, student=student, subject=subject)
        self.assertEqual(combined.score, Decimal('50.00'))

    def test_cannot_change_marking_scale_after_paper_marks_exist(self):
        token = set_current_school_id(self.school.pk)
        try:
            level = ClassLevel.objects.create(school=self.school, name='Grade 9', level_type='JUNIOR')
            year = AcademicYear.objects.create(
                school=self.school, name='2027', start_date=date(2027, 1, 1), end_date=date(2027, 12, 31)
            )
            term = Term.objects.create(
                school=self.school, academic_year=year, name='Term 1',
                start_date=date(2027, 1, 1), end_date=date(2027, 4, 30)
            )
            subject = Subject.objects.create(school=self.school, name='Mathematics', code='MATH')
            exam = Examination.objects.create(school=self.school, name='Opener', academic_year=year, term=term, class_level=level)
            student = Student.objects.create(school=self.school, admission_number='PAPER-002', first_name='Brian', last_name='Test', class_level=level)
            paper = SubjectPaper.objects.create(school=self.school, subject=subject, name='Paper 1', maximum_marks=100, ratio=Decimal('1'))
            PaperMark.objects.create(school=self.school, examination=exam, student=student, subject_paper=paper, score=Decimal('60'))
        finally:
            reset_current_school_id(token)
        officer = self.make_user('paper_ratio_edit_officer', 'examination-officer')
        self.client.force_login(officer)
        response = self.client.post(reverse('subject_paper_ratio_edit', args=[paper.pk]), {
            'subject': str(subject.pk), 'name': 'Paper 1', 'maximum_marks': '80', 'ratio': '1',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Maximum marks cannot be changed after marks have been recorded.')
