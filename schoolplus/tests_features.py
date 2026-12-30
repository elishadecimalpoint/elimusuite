import re
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from academics.tests import PW, Base
from boarding.models import Exeat
from bursaries.models import BursaryAward, Sponsor
from community.models import LeaveRequest, LeaveType
from fintech.models import Budget
from payroll.models import PayProfile, Payslip, PayrollRun
from school.models import (ClassLevel, Expense, FeeCharge, FeeItem, FinanceApprovalLimit, Guardian, Mark, Payment, PaymentVoucher, PurchaseOrder, StaffMember, Stream, Student, Subject, Supplier, Term)
from . import forecast, idcards
from .models import ExamTarget, Homework, HomeworkSubmission
from .tests import PlusBase, User

pdf_pages = lambda b: len(re.findall(rb'/Type\s*/Page\b(?!s)', b))


def stamp(dt):
    return timezone.localtime(dt).strftime('%Y-%m-%dT%H:%M')


class HomeworkTests(PlusBase):
    def make(self, days=1, **kw):
        with self.ctx():
            return Homework.objects.create(title=kw.pop('title', 'Fractions'), instructions='Do questions 1 to 5', class_level=kw.pop('class_level', self.level), subject=self.maths,
                                           due_at=timezone.now() + timedelta(days=days), max_score=10, **kw)

    def parent(self):
        self.client.force_login(User.objects.get(username='parent'))

    def test_teacher_sets_homework_and_sees_who_is_missing(self):
        self.staff('hw1', 'teacher')
        r = self.client.post(reverse('homework_list'), {'title': 'Algebra worksheet', 'instructions': 'Page 12', 'class_level': self.level.pk, 'subject': self.maths.pk,
                                                         'due_at': stamp(timezone.now() + timedelta(days=2)), 'max_score': 20, 'allow_text': 'on', 'allow_file': 'on', 'published': 'on'}, follow=True)
        self.assertContains(r, 'Algebra worksheet')
        self.assertContains(r, 'Missing')
        self.assertContains(r, 'Waiting')
        self.assertContains(r, 'Baraka Mutua')
        self.assertContains(self.client.get(reverse('homework_list')), '0 / 2')

    def test_on_time_and_late_hand_in_is_flagged(self):
        hw_open, hw_late = self.make(1, title='Open one'), self.make(-1, title='Past due')
        self.parent()
        r = self.client.post(reverse('portal_homework_submit', args=[hw_open.pk, self.student.pk]), {'text': 'My answers'}, follow=True)
        self.assertContains(r, 'Homework handed in on time')
        r = self.client.post(reverse('portal_homework_submit', args=[hw_late.pk, self.student.pk]), {'text': 'Sorry, late'}, follow=True)
        self.assertContains(r, 'Handed in late')
        with self.ctx():
            self.assertFalse(HomeworkSubmission.objects.get(homework=hw_open).late)
            self.assertTrue(HomeworkSubmission.objects.get(homework=hw_late).late)
        self.assertContains(self.client.get(reverse('portal_homework')), 'Handed in late')
        self.staff('hw2', 'teacher')
        r = self.client.get(reverse('homework_detail', args=[hw_late.pk]))
        self.assertContains(r, 'Late')
        self.assertContains(r, 'Sorry, late')

    def test_empty_hand_in_and_disallowed_ways_are_refused(self):
        hw = self.make(1, allow_file=False)
        self.parent()
        url = reverse('portal_homework_submit', args=[hw.pk, self.student.pk])
        self.assertContains(self.client.post(url, {'text': '   '}), 'Type an answer or upload the work')
        self.assertNotContains(self.client.get(url), 'name="file"')
        bad = SimpleUploadedFile('x.exe', b'MZ')
        hw2 = self.make(1, title='Files only', allow_text=False)
        self.assertContains(self.client.post(reverse('portal_homework_submit', args=[hw2.pk, self.student.pk]), {'file': bad}), 'Upload a PDF')

    def test_marking_feedback_and_locking(self):
        hw = self.make(1)
        self.parent()
        url = reverse('portal_homework_submit', args=[hw.pk, self.student.pk])
        self.client.post(url, {'text': 'Answer'})
        self.staff('hw3', 'teacher')
        d = reverse('homework_detail', args=[hw.pk])
        r = self.client.post(d, {f'score_{self.student.pk}': '25', f'fb_{self.student.pk}': 'x'}, follow=True)
        self.assertContains(r, 'must be between 0 and 10')
        r = self.client.post(d, {f'score_{self.student.pk}': 'abc'}, follow=True)
        self.assertContains(r, 'is not a number')
        r = self.client.post(d, {f'score_{self.student.pk}': '8.5', f'fb_{self.student.pk}': 'Good work, show your steps'}, follow=True)
        self.assertContains(r, 'saved for 1 learner')
        with self.ctx():
            s = HomeworkSubmission.objects.get()
            self.assertEqual((s.score, s.marked_by.username), (Decimal('8.50'), 'hw3'))
        self.parent()
        page_ = self.client.get(url)
        self.assertContains(page_, 'Good work, show your steps')
        self.assertContains(page_, '8.5 / 10')
        self.assertNotContains(page_, 'Hand in</button>')
        self.client.post(url, {'text': 'Changed after marking'})
        with self.ctx():
            self.assertEqual(HomeworkSubmission.objects.get().text, 'Answer')       # locked once marked
        self.assertContains(self.client.get(reverse('portal_homework')), 'Marked: 8.5 / 10')

    def test_files_are_private(self):
        hw = self.make(1)
        self.parent()
        f = SimpleUploadedFile('work.pdf', b'%PDF-1.4 work', content_type='application/pdf')
        self.client.post(reverse('portal_homework_submit', args=[hw.pk, self.student.pk]), {'file': f})
        with self.ctx():
            sub = HomeworkSubmission.objects.get()
        url = reverse('homework_sub_file', args=[sub.pk])
        self.assertEqual(self.client.get(url).status_code, 200)             # the child's own parent
        other_parent = User.objects.create_user('parent2', password=PW)
        with self.ctx():
            g = Guardian.objects.create(full_name='Other Parent', phone='0711', user=other_parent)
            self.other.guardians.add(g)
        self.client.force_login(other_parent)
        self.assertEqual(self.client.get(url).status_code, 404)             # another child's parent
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.staff('hw4', 'teacher')
        self.assertEqual(self.client.get(url).status_code, 200)             # the teacher

    def test_only_the_right_class_and_stream_see_it(self):
        with self.ctx():
            g8 = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
            west = Stream.objects.create(name='West', class_level=self.level)
        self.make(1, title='Grade 8 task', class_level=g8)
        self.make(1, title='West only', stream=west)
        self.make(1, title='Everyone in Grade 7')
        self.parent()
        r = self.client.get(reverse('portal_homework'))
        self.assertContains(r, 'Everyone in Grade 7')
        self.assertNotContains(r, 'Grade 8 task')
        self.assertNotContains(r, 'West only')
        with self.ctx():
            g8hw = Homework.objects.get(title='Grade 8 task')
        self.assertEqual(self.client.get(reverse('portal_homework_submit', args=[g8hw.pk, self.student.pk])).status_code, 404)

    def test_roles(self):
        self.staff('gate7', 'gatekeeper')
        self.assertIn(self.client.get(reverse('homework_list')).status_code, (302, 403))


class TargetTests(PlusBase):
    def set_targets(self, all_target='70', east='90'):
        return self.client.post(reverse('targets_home'), {'term': self.term.pk, 'class': self.level.pk, f't_0_{self.maths.pk}': all_target, f't_{self.stream.pk}_{self.maths.pk}': east}, follow=True)

    def setUp(self):
        super().setUp()
        with self.ctx():
            self.maths.class_level.add(self.level)

    def test_set_targets_and_compare_with_results(self):
        self.staff('dos7', 'dos')
        r = self.set_targets()
        self.assertContains(r, 'Targets saved')
        with self.ctx():
            self.assertEqual(ExamTarget.objects.count(), 2)
        url = reverse('targets_compare') + f'?exam={self.exam.pk}'
        r = self.client.get(url)
        self.assertContains(r, 'Target met')                 # class-wide: 80% against 70%
        self.assertContains(r, '<svg')
        self.assertContains(r, '+10.0')
        r = self.client.get(url + '&stream=East')
        self.assertContains(r, 'Below target')               # East has its own 90% target
        self.assertContains(r, '-10.0')
        self.assertContains(self.client.get(url), 'Subjects on target')
        self.set_targets(all_target='', east='')             # clearing removes them
        with self.ctx():
            self.assertEqual(ExamTarget.objects.count(), 0)
        self.assertContains(self.client.get(url), 'No targets are set')

    def test_target_form_validation(self):
        self.staff('dos8', 'dos')
        self.assertContains(self.set_targets(all_target='150', east=''), 'between 0 and 100')
        self.assertContains(self.set_targets(all_target='abc', east=''), 'is not a number')
        with self.ctx():
            self.assertEqual(ExamTarget.objects.count(), 0)

    def test_heatmap_shows_gap_to_target_and_a_chart(self):
        self.staff('dos9', 'dos')
        self.set_targets()
        r = self.client.get(reverse('analytics_heatmap') + f'?exam={self.exam.pk}&mode=gap')
        self.assertContains(r, 'hsl(0,70%,85%)')            # East: 80 against 90, more than 5 below
        self.assertContains(r, '-10')
        self.assertContains(r, 'Gap to target')
        self.assertContains(r, '<svg')
        self.assertContains(r, 'Target')
        plain = self.client.get(reverse('analytics_heatmap') + f'?exam={self.exam.pk}')
        self.assertContains(plain, 'Targets vs results')

    def test_roles(self):
        self.staff('t9', 'teacher')
        self.assertIn(self.client.get(reverse('targets_home')).status_code, (302, 403))


class IdCardTests(PlusBase):
    def test_pdf_pages_and_filters(self):
        self.staff('idc1', 'school-admin')
        both = self.client.get(reverse('id_card_pdf') + '?back=1')
        self.assertEqual(both['Content-Type'], 'application/pdf')
        self.assertTrue(both.content.startswith(b'%PDF'))
        front_only = self.client.get(reverse('id_card_pdf'))
        self.assertEqual((pdf_pages(front_only.content), pdf_pages(both.content)), (1, 2))      # 2 learners fit on one sheet
        one = self.client.get(reverse('id_card_pdf') + f'?adm={self.student.admission_number}&valid=Dec 2028&back=1')
        self.assertEqual(one.status_code, 200)
        with self.ctx():
            students = list(Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream'))
        many = idcards.build_pdf(students * 6, self.school, both_sides=True)                    # 12 cards: two sheets, each with a back
        self.assertEqual(pdf_pages(many), 4)
        self.assertEqual(pdf_pages(idcards.build_pdf([], self.school)), 1)

    def test_long_names_and_missing_photo_do_not_break(self):
        with self.ctx():
            long = Student.objects.create(admission_number='ADM/2030/9999', first_name='Wanjiru-Wambui-Njeri-Muthoni', last_name='Kamau-Ndung\'u-Gathoni-Wairimu', class_level=self.level)
        self.assertTrue(idcards.build_pdf([long], self.school).startswith(b'%PDF'))

    def test_page_button_and_old_gate_cards(self):
        self.staff('idc2', 'school-admin')
        self.assertContains(self.client.get(reverse('id_cards_page')), 'Create ID cards')
        self.assertContains(self.client.get(reverse('learner_profile', args=[self.student.pk])), 'ID card (PDF)')
        old = self.client.get(reverse('gate_cards'))
        self.assertEqual(old.status_code, 200)

    def test_roles(self):
        self.client.force_login(User.objects.get(username='parent'))
        self.assertIn(self.client.get(reverse('id_card_pdf')).status_code, (302, 403))
        self.client.logout()
        self.staff('idc4', 'gatekeeper')
        self.assertEqual(self.client.get(reverse('id_card_pdf')).status_code, 200)


class ApprovalInboxTests(PlusBase):
    def setUp(self):
        super().setUp()
        creator = User.objects.create_user('creator', password=PW)
        with self.ctx():
            lt = LeaveType.objects.create(name='Annual', days_per_year=21)
            clerk = StaffMember.objects.create(full_name='Clerk Wambui', staff_number='C1')
            LeaveRequest.objects.create(staff=clerk, leave_type=lt, start_date=date(2028, 3, 1), end_date=date(2028, 3, 3), days=3, reason='Family')
            run = PayrollRun.objects.create(year=2028, month=2, created_by=creator)
            sup = Supplier.objects.create(name='Books Ltd')
            PaymentVoucher.objects.create(voucher_number='PV-1', supplier=sup, voucher_date=date(2028, 2, 2), description='Textbooks', amount=Decimal('5000'), status='SUBMITTED', created_by=creator)
            PaymentVoucher.objects.create(voucher_number='PV-2', supplier=sup, voucher_date=date(2028, 2, 2), description='Chalk', amount=Decimal('100'), status='SUBMITTED', created_by=creator)
            PurchaseOrder.objects.create(order_number='PO-1', supplier=sup, order_date=date(2028, 2, 3), status='SUBMITTED', created_by=creator)
            Exeat.objects.create(student=self.student, reason='Family wedding', leave_at=timezone.now() + timedelta(days=2), return_by=timezone.now() + timedelta(days=4), status='REQUESTED')
            Budget.objects.create(name='2028 budget', start_date=date(2028, 1, 1), end_date=date(2028, 12, 31))
            BursaryAward.objects.create(student=self.student, sponsor=Sponsor.objects.create(name='CDF Bomet'), term=self.term, amount=Decimal('20000'), received=Decimal('5000'), status='PART')
        self.run_pk = run.pk

    def test_bursar_sees_money_approvals_and_follow_ups_only(self):
        self.staff('bursar7', 'bursar')
        r = self.client.get(reverse('approvals_inbox'))
        self.assertContains(r, 'Payment vouchers (2)')
        self.assertContains(r, 'Purchase orders (1)')
        self.assertContains(r, 'Textbooks')
        self.assertContains(r, 'Books Ltd')
        self.assertContains(r, 'CDF Bomet')
        self.assertContains(r, '15,000')                         # 20,000 pledged less 5,000 received
        self.assertNotContains(r, 'Clerk Wambui')                # leave is for approvers of leave
        self.assertNotContains(r, 'Family wedding')
        self.assertNotContains(r, 'Payroll for')

    def test_principal_sees_leave_payroll_and_budget(self):
        self.staff('princ7', 'principal')
        r = self.client.get(reverse('approvals_inbox'))
        self.assertContains(r, 'Clerk Wambui')
        self.assertContains(r, 'Payroll for February 2028')
        self.assertContains(r, 'Staff leave (1)')
        self.assertContains(r, reverse('payroll_run', args=[self.run_pk]))

    def test_own_leave_and_own_vouchers_are_left_out(self):
        me = self.staff('bursar8', 'bursar')
        with self.ctx():
            PaymentVoucher.objects.create(voucher_number='PV-3', voucher_date=date(2028, 2, 2), description='My own', amount=Decimal('10'), status='SUBMITTED', created_by=me)
        self.assertNotContains(self.client.get(reverse('approvals_inbox')), 'My own')
        princ = self.staff('princ8', 'principal')
        with self.ctx():
            mine = StaffMember.objects.create(full_name='Principal Self', staff_number='P1', user=princ)
            LeaveRequest.objects.create(staff=mine, leave_type=LeaveType.objects.first(), start_date=date(2028, 3, 1), end_date=date(2028, 3, 2), days=2)
        self.assertNotContains(self.client.get(reverse('approvals_inbox')), 'Principal Self')

    def test_approval_limit_is_respected(self):
        self.staff('bursar9', 'bursar')
        with self.ctx():
            FinanceApprovalLimit.objects.create(group_name='bursar', maximum_amount=Decimal('1000'), may_approve_vouchers=True, may_approve_purchase_orders=True)
        r = self.client.get(reverse('approvals_inbox'))
        self.assertContains(r, 'Above your approval limit')
        self.assertEqual(r.content.decode().count('Above your approval limit'), 1)      # only the KES 5,000 voucher; the KES 100 one is within the limit

    def test_teachers_have_no_inbox(self):
        self.staff('teach9', 'teacher')
        self.assertIn(self.client.get(reverse('approvals_inbox')).status_code, (302, 403))


class ForecastTests(PlusBase):
    def seed(self):
        """A year of history: Term 1 billed 30,000 in Jan, collections 9,000 in Jan 2027, 12,000 in Feb 2027 ... and Jan/Feb/Mar 2028 higher."""
        today = date(2028, 6, 15)
        with self.ctx():
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('45000'))
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term2, fee_item=item, amount=Decimal('45000'))
            n = 0
            for y, m, amt in [(2027, 7, 6000), (2027, 8, 6000), (2027, 9, 8000), (2027, 10, 4000), (2027, 11, 3000), (2027, 12, 1000), (2028, 1, 10000), (2028, 2, 12000), (2028, 3, 9000), (2028, 4, 5000), (2028, 5, 4000)]:
                n += 1
                Payment.objects.create(student=self.student, term=self.term, receipt_number=f'F{n}', amount=Decimal(amt), payment_date=date(y, m, 5))
            for m in range(1, 6):
                Expense.objects.create(date=date(2028, m, 10), category='UTILITIES', description='Power', amount=Decimal('6000'))
        return today

    def test_estimate_uses_last_years_pattern_balances_payroll_and_expenses(self):
        today = self.seed()
        with self.ctx():
            staff = StaffMember.objects.create(full_name='Teacher One', staff_number='T1')
            prof = PayProfile.objects.create(staff=staff, category='TEACHING', basic_salary=Decimal('50000'))
            run = PayrollRun.objects.create(year=2028, month=5)
            Payslip.objects.create(run=run, profile=prof, basic=Decimal('50000'), gross=Decimal('50000'), employer_nssf=Decimal('3000'), employer_housing_levy=Decimal('750'))
            f = forecast.build(today, 6, Decimal('100000'))
        rows = f['rows']
        self.assertEqual([r['label'] for r in rows], ['Jun 2028', 'Jul 2028', 'Aug 2028', 'Sep 2028', 'Oct 2028', 'Nov 2028'])
        self.assertFalse(f['fallback'])
        self.assertEqual(f['payroll'], Decimal('53750'))
        self.assertEqual(f['other'], Decimal('5000'))                              # 25,000 over the last six months: 5 x 6,000 = 30,000 / 6
        self.assertEqual(rows[0]['out'], Decimal('58750'))
        self.assertEqual(rows[1]['income'] > 0 and rows[1]['low'] < rows[1]['income'] < rows[1]['high'], True)
        self.assertEqual(rows[0]['cash'], Decimal('100000') + rows[0]['net'])
        self.assertEqual(rows[1]['cash'], rows[0]['cash'] + rows[1]['net'])
        self.assertEqual(f['owed'], Decimal('90000') - sum(Decimal(x) for x in (6000, 6000, 8000, 4000, 3000, 1000, 10000, 12000, 9000, 5000, 4000)))

    def test_little_history_falls_back_to_half_of_the_balances(self):
        with self.ctx():
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('30000'))
            f = forecast.build(date(2028, 6, 15), 6)
        self.assertTrue(f['fallback'])
        self.assertEqual([r['income'] for r in f['rows']], [Decimal('5000')] * 3 + [Decimal('0')] * 3)

    def test_page_says_it_is_an_estimate_and_draws_a_chart(self):
        self.staff('bursar10', 'bursar')
        r = self.client.get(reverse('cashflow_forecast') + '?months=9&opening=250,000')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'This is an estimate, not a promise')
        self.assertContains(r, 'How this estimate is made')
        self.assertContains(r, '<svg')
        self.assertContains(r, 'Running cash')
        self.assertContains(r, '9 months')
        self.assertEqual(self.client.get(reverse('cashflow_forecast') + '?months=abc&opening=zzz').status_code, 200)

    def test_teachers_cannot_open_it(self):
        self.staff('teach11', 'teacher')
        self.assertIn(self.client.get(reverse('cashflow_forecast')).status_code, (302, 403))
