from django.urls import reverse

from analytics.models import SubjectAllocation
from .models import StaffMember, Stream, Student, Subject
from django.test import TestCase
from . import test_subject_paper_ratios as ratios


class ExamPagesTests(TestCase):
    setUpTestData = classmethod(ratios.SubjectPaperRatioTests.setUpTestData.__func__)
    make_user = ratios.SubjectPaperRatioTests.make_user
    def test_my_classes_and_term_groups(self):
        from datetime import date
        from .models import AcademicYear, ClassLevel, Examination, Term
        from .tenant import set_current_school_id, reset_current_school_id
        user = self.make_user('exam_pages_officer', 'examination-officer')
        token = set_current_school_id(self.school.pk)
        try:
            year = AcademicYear.objects.create(name='2026', start_date=date(2026, 1, 1), end_date=date(2026, 11, 30))
            term = Term.objects.create(academic_year=year, name='Term 3', start_date=date(2026, 9, 1), end_date=date(2026, 11, 30))
            level = ClassLevel.objects.create(name='Grade 10')
            stream = Stream.objects.create(class_level=level, name='East')
            subject = Subject.objects.create(name='Computer Studies')
            teacher = StaffMember.objects.create(user=user, full_name='T One', staff_number='T1', role='Teacher')
            SubjectAllocation.objects.create(stream=stream, subject=subject, teacher=teacher)
            exam = Examination.objects.create(name='End Term', academic_year=year, term=term, class_level=level)
        finally:
            reset_current_school_id(token)
        self.client.force_login(user)
        home = self.client.get(reverse('assessment_home'))
        self.assertContains(home, 'My classes')
        self.assertContains(home, f'?subject={subject.pk}&amp;stream={stream.pk}')
        self.assertContains(self.client.get(reverse('examination_list')), 'Term 3')
        response = self.client.get(reverse('examination_marks', args=[exam.pk]) + f'?subject={subject.pk}')
        self.assertRedirects(response, reverse('marks_entry', args=[exam.pk]) + f'?subject={subject.pk}', fetch_redirect_response=False)
