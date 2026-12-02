from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse

from academics.tests import Base, PW
from school.models import FeeItem, FeeCharge, Payment, Expense, LedgerAccount, GradeBand, Book, BookCopy, Loan
from school.tenant import set_current_school_id, reset_current_school_id
from fintech.models import Budget, BudgetLine
from .registry import REPORTS


class ReportsCentreTests(Base):
    def setUp(self):
        token = set_current_school_id(self.school.pk)
        try:
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'), due_date=date(2028, 1, 31))
            Payment.objects.create(student=self.student, term=self.term, receipt_number='R1', amount=Decimal('4000'), method='MPESA', payment_date=date(2028, 2, 1))
            Expense.objects.create(category='Utilities', description='Water', amount=Decimal('900'), payment_method='CASH', date=date(2028, 2, 3))
            GradeBand.objects.create(name='EE', minimum=75, maximum=100, points=4)
            GradeBand.objects.create(name='ME', minimum=0, maximum=74.99, points=3)
            self.budget = Budget.objects.create(name='FY', start_date=date(2026, 1, 1), end_date=date(2028, 12, 31))
            BudgetLine.objects.create(budget=self.budget, account=LedgerAccount.objects.get(code='4000'), original_amount=Decimal('20000'))
            book = Book.objects.create(title='Kigogo')
            Loan.objects.create(copy=BookCopy.objects.create(book=book, accession_number='A1', status='BORROWED'), student=self.student, due_date=date(2028, 1, 1))
        finally:
            reset_current_school_id(token)

    def test_every_report_runs_and_exports(self):
        admin = get_user_model().objects.create_superuser('rep_admin', 'a@x.ke', PW)
        self.client.force_login(admin)
        session = self.client.session; session['active_school_id'] = self.school.pk; session.save()
        acct = LedgerAccount.all_objects.get(school=self.school, code='1100')
        common = f'term={self.term.pk}&exam={self.exam.pk}&account={acct.pk}&budget={self.budget.pk}&class_level={self.level.pk}&date_from=2026-01-01&date_to=2028-12-31&as_at=2028-12-31&on_date=2028-01-10&year=2028'
        self.assertGreaterEqual(len(REPORTS), 30)
        for key in REPORTS:
            url = reverse('report_view', args=[key]) + '?' + common
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, key)
            self.assertNotContains(r, 'Choose ', msg_prefix=key)
            for fmt in ('csv', 'xlsx', 'pdf'):
                self.assertEqual(self.client.get(url + f'&format={fmt}').status_code, 200, f'{key} {fmt}')
        page = self.client.get(reverse('report_view', args=['fee_balances']) + '?' + common)
        self.assertContains(page, '6,000.00')  # 10,000 billed − 4,000 paid
        mark = self.client.get(reverse('report_view', args=['mark_sheet']) + '?' + common)
        self.assertContains(mark, 'Baraka')
        aged = self.client.get(reverse('report_view', args=['aged_debtors']) + '?' + common)
        self.assertContains(aged, 'Over 180 days')
        self.assertTrue(self.client.get(reverse('report_view', args=['trial_balance']) + '?' + common + '&format=pdf').content.startswith(b'%PDF'))

    def test_reports_respect_roles(self):
        self.staff('rep_teacher', 'teacher')
        home = self.client.get(reverse('reports_home'))
        self.assertContains(home, 'Mark sheet')
        self.assertNotContains(home, 'Fee balances')
        self.assertEqual(self.client.get(reverse('report_view', args=['fee_balances'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('report_view', args=['nope'])).status_code, 404)
        self.client.logout()
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('report_view', args=['class_list'])).status_code, 403)
