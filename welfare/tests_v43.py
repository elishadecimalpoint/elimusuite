"""Tests for the v4.3 enhancements: learner + parent registration, up to 3 teachers per class-subject, clubs with several
patrons and attendance, library barcodes / scan desk / staff borrowers, messages to a club or hostel, report centre additions."""
from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school.models import Student, Guardian, StaffMember, Subject, Book, BookCopy, Loan
from school.tenant import set_current_school_id, reset_current_school_id


class _C:
    def __init__(self, sid):
        self.sid = sid

    def __enter__(self):
        self.t = set_current_school_id(self.sid)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


class V43(Base):
    def ctx(self):
        return _C(self.school.pk)

    def mk_staff(self, name, number):
        with self.ctx():
            return StaffMember.objects.create(full_name=name, staff_number=number, phone='0711000111')


class LearnerParentRegistrationTests(V43):
    def form(self, **kw):
        d = {'first_name': 'Kevin', 'last_name': 'Mutua', 'gender': 'M', 'class_level': self.level.pk, 'stream': self.stream.pk, 'status': 'ACTIVE',
             'admission_date': '2028-01-10', 'date_of_birth': '2015-03-02', 'g_name': 'Mary Mutua', 'g_phone': '+254 700 000000', 'g_relationship': 'Mother'}
        d.update(kw)
        return d

    def test_parent_with_same_phone_is_linked_not_duplicated(self):
        self.staff('reg1', 'school-admin')
        r = self.client.post(reverse('student_create'), self.form(), follow=True)
        self.assertContains(r, 'Linked to existing parent Mary Mutua')
        with self.ctx():
            self.assertEqual(Guardian.objects.filter(full_name='Mary Mutua').count(), 1)
            kevin = Student.objects.get(first_name='Kevin')
            self.assertEqual(list(kevin.guardians.values_list('full_name', flat=True)), ['Mary Mutua'])
            self.assertEqual(Guardian.objects.get(full_name='Mary Mutua').students.count(), 2)  # siblings

    def test_new_parent_created_and_duplicate_learner_warned(self):
        self.staff('reg2', 'school-admin')
        self.client.post(reverse('student_create'), self.form(first_name='Anne', g_name='John Otieno', g_phone='0722333444', date_of_birth='2014-05-05'))
        with self.ctx():
            self.assertTrue(Guardian.objects.filter(full_name='John Otieno', phone='0722333444').exists())
        r = self.client.post(reverse('student_create'), self.form(first_name='Anne', g_name='', g_phone='', date_of_birth='2014-05-05'))
        self.assertContains(r, 'is already registered')
        self.client.post(reverse('student_create'), self.form(first_name='Anne', g_name='', g_phone='', date_of_birth='2014-05-05', confirm_duplicate='1'))
        with self.ctx():
            self.assertEqual(Student.objects.filter(first_name='Anne').count(), 2)

    def test_phone_without_name_for_new_parent_is_refused(self):
        self.staff('reg3', 'school-admin')
        r = self.client.post(reverse('student_create'), self.form(g_name='', g_phone='0799888777'))
        self.assertContains(r, "Enter the parent")


class SubjectTeachersTests(V43):
    def test_up_to_three_teachers_and_no_duplicates(self):
        from analytics.models import SubjectAllocation
        a, b, c, d = (self.mk_staff(n, f'T{i}') for i, n in enumerate(['Ann', 'Ben', 'Cate', 'Dan']))
        self.staff('dos1', 'school-admin')
        url = reverse('analytics_settings')
        base = {'action': 'allocation', 'stream': self.stream.pk}
        self.client.post(url, {**base, f'teacher_{self.maths.pk}': a.pk, f'co1_{self.maths.pk}': b.pk, f'co2_{self.maths.pk}': c.pk})
        with self.ctx():
            al = SubjectAllocation.objects.get(stream=self.stream, subject=self.maths)
            self.assertEqual([t.full_name for t in al.all_teachers], ['Ann', 'Ben', 'Cate'])
        r = self.client.post(url, {**base, f'teacher_{self.maths.pk}': a.pk, f'co1_{self.maths.pk}': a.pk, f'co2_{self.maths.pk}': ''}, follow=True)
        self.assertContains(r, 'selected more than once')
        r = self.client.post(url, {**base, f'teacher_{self.maths.pk}': '', f'co1_{self.maths.pk}': d.pk, f'co2_{self.maths.pk}': ''}, follow=True)
        self.assertContains(r, 'choose the main teacher')
        r = self.client.get(reverse('teaching_assignments'))
        self.assertContains(r, 'Co-teacher')
        self.assertContains(r, 'Cate')
        self.assertEqual(self.client.get(reverse('teaching_assignments') + '?export=xlsx').status_code, 200)

    def test_teacher_sees_only_own_assignments(self):
        from analytics.models import SubjectAllocation
        user = self.staff('tch1', 'teacher')
        with self.ctx():
            me = StaffMember.objects.create(full_name='Me Teacher', staff_number='T9', user=user)
            other = StaffMember.objects.create(full_name='Other Person', staff_number='T8')
            SubjectAllocation.objects.create(stream=self.stream, subject=self.maths, teacher=other).co_teachers.add(me)
        r = self.client.get(reverse('teaching_assignments'))
        self.assertContains(r, 'My classes and subjects')
        self.assertContains(r, 'Co-teacher')
        self.assertNotContains(r, '<h2>Other Person</h2>')


class ClubsTests(V43):
    def test_multiple_patrons_attendance_and_reports(self):
        from welfare.models import Club, ClubActivity
        p1, p2 = self.mk_staff('Patron One', 'P1'), self.mk_staff('Patron Two', 'P2')
        self.staff('dp9', 'deputy-principal')
        self.client.post(reverse('club_list'), {'name': 'Drama', 'kind': 'CLUB', 'patron': p1.pk, 'assistant_patrons': [p2.pk], 'active': 'on'})
        with self.ctx():
            club = Club.objects.get(name='Drama')
            self.assertEqual(club.patron_names, ['Patron One', 'Patron Two'])
        r = self.client.post(reverse('club_list'), {'name': 'Drama 2', 'kind': 'CLUB', 'patron': p1.pk, 'assistant_patrons': [p1.pk], 'active': 'on'})
        self.assertContains(r, 'main patron is already selected')
        self.client.post(reverse('club_detail', args=[club.pk]), {'form': 'members', 'students': [self.student.pk, self.other.pk], 'role': 'MEMBER'})
        self.client.post(reverse('club_detail', args=[club.pk]), {'form': 'activity', 'date': '2028-02-03', 'title': 'Rehearsal', 'attendees': [self.student.pk]})
        with self.ctx():
            act = ClubActivity.objects.get(title='Rehearsal')
            self.assertEqual(act.attendance, 1)
        r = self.client.get(reverse('club_detail', args=[club.pk]))
        self.assertContains(r, '1/1 (100%)')
        self.assertContains(r, 'Patron One, Patron Two')
        r = self.client.get(reverse('report_view', args=['club_members']) + f'?club={club.pk}')
        self.assertContains(r, '1/1')
        r = self.client.get(reverse('report_view', args=['club_participation']) + '?date_from=2028-01-01&date_to=2028-12-31')
        self.assertContains(r, 'Drama')


class LibraryTests(V43):
    def setUp(self):
        super().setUp()
        with self.ctx():
            self.book = Book.objects.create(title='Blossoms of the Savannah', author='H. R. Ole Kulet')
            self.copy = BookCopy.objects.create(book=self.book, accession_number='LIB-0001')
            self.teacher = StaffMember.objects.create(full_name='Jane Librarian', staff_number='STF-7')
            self.school.library_fine_per_day = Decimal('10')
            self.school.save()

    def test_scan_desk_issue_and_return_with_fine(self):
        self.staff('lib1', 'school-admin')
        url = reverse('library_desk')
        r = self.client.post(url, {'code': 'LIB-0001'}, follow=True)
        self.assertContains(r, 'Scan a learner or staff card first')
        self.client.post(url, {'code': self.student.admission_number})
        r = self.client.post(url, {'code': 'lib-0001'}, follow=True)
        self.assertContains(r, 'Issued: Blossoms of the Savannah')
        with self.ctx():
            loan = Loan.objects.get(copy=self.copy, returned_at__isnull=True)
            self.assertEqual(loan.student, self.student)
            loan.due_date = timezone.localdate() - timedelta(days=3)
            loan.save()
        r = self.client.post(url, {'code': 'LIB-0001'}, follow=True)
        self.assertContains(r, '3 day(s) late')
        with self.ctx():
            loan.refresh_from_db()
            self.assertEqual(loan.fine_amount, Decimal('30.00'))
            self.copy.refresh_from_db()
            self.assertEqual(self.copy.status, 'AVAILABLE')
        r = self.client.post(url, {'code': 'NOPE-999'}, follow=True)
        self.assertContains(r, 'was not found')

    def test_staff_can_borrow_and_labels_cards_pdf(self):
        self.staff('lib2', 'school-admin')
        url = reverse('library_desk')
        self.client.post(url, {'code': 'STF-7'})
        self.client.post(url, {'code': 'LIB-0001'})
        with self.ctx():
            loan = Loan.objects.get(copy=self.copy)
            self.assertEqual(loan.staff, self.teacher)
            self.assertIsNone(loan.student)
            self.assertEqual(loan.borrower_name, 'Jane Librarian')
        self.assertContains(self.client.get(reverse('library_loans')), 'Jane Librarian')
        for name in ('library_labels', 'library_cards'):
            r = self.client.get(reverse(name))
            self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.get(reverse('library_cards') + '?who=staff')['Content-Type'], 'application/pdf')
        for key in ('overdue_books', 'borrowing_history', 'library_usage', 'books_on_loan'):
            self.assertEqual(self.client.get(reverse('report_view', args=[key])).status_code, 200, key)

    def test_issue_form_needs_exactly_one_borrower(self):
        self.staff('lib3', 'school-admin')
        r = self.client.post(reverse('loan_issue'), {'copy': self.copy.pk, 'student': self.student.pk, 'staff': self.teacher.pk,
                                                     'issued_at': '2028-02-01', 'due_date': '2028-02-10'})
        self.assertContains(r, 'either a learner or a staff member')


class GroupMessageTests(V43):
    def test_message_to_club_and_hostel_parents(self):
        from welfare.models import Club, ClubMember
        from boarding.models import Hostel, Allocation
        from parentcomms.models import ParentNotice
        from parentcomms import services
        with self.ctx():
            patron = StaffMember.objects.create(full_name='Club Patron', staff_number='CP1')
            club = Club.objects.create(name='Science', patron=patron)
            ClubMember.objects.create(club=club, student=self.student)
            hostel = Hostel.objects.create(name='Elgon', gender='MIXED')
            Allocation.objects.create(student=self.other, hostel=hostel)
            n = ParentNotice(title='Trip', scope='CLUB', club=club, include_info=True, info_text='x')
            self.assertEqual([s.pk for s in services.students_for(n)], [self.student.pk])
            self.assertIn('Patron, Science', [t['reason'] for t in services.staff_to_tag(n, self.school, list(services.students_for(n)))])
            h = ParentNotice(title='Boarders', scope='HOSTEL', hostel=hostel, include_info=True, info_text='x')
            self.assertEqual([s.pk for s in services.students_for(h)], [self.other.pk])
        self.staff('msg1', 'school-admin')
        r = self.client.post(reverse('parent_notice_compose'), {'title': 'Science trip', 'include_info': '1', 'info_text': 'Trip on Friday', 'scope': 'CLUB',
                                                                'club': club.pk, 'by_portal': '1', 'action': 'preview'})
        self.assertContains(r, 'Mary Mutua')


class NavigationTests(V43):
    def test_back_button_on_inner_pages_not_dashboard(self):
        self.staff('nav1', 'school-admin')
        self.assertContains(self.client.get(reverse('student_list')), 'id="esBack"')
        self.assertNotContains(self.client.get('/'), 'id="esBack"')


class LibraryTwoWaysTests(V43):
    def test_library_offers_manual_and_scan(self):
        self.staff('lib9', 'school-admin')
        r = self.client.get(reverse('library_home'))
        self.assertContains(r, 'Manual capture')
        self.assertContains(r, reverse('loan_issue'))
        self.assertContains(r, 'Scan barcode')
        self.assertContains(r, reverse('library_desk'))
        self.assertContains(self.client.get(reverse('loan_issue')), 'Scan barcode instead')
        self.assertContains(self.client.get(reverse('library_desk')), 'Manual capture instead')
        r = self.client.get(reverse('library_loans'))
        self.assertContains(r, 'Issue manually')
        self.assertContains(r, 'Scan barcode')
