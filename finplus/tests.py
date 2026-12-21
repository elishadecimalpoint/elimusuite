from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school.models import FeeItem, FeeCharge, Payment, JournalEntry, SMSMessage, Guardian
from school.tenant import set_current_school_id, reset_current_school_id
from .models import PaymentPlan, Fund, FundTransaction, Lease, LeaseLine
from .services import build_schedule, build_lease_lines, student_balance, plan_progress


class FinBase(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)
        self.item = FeeItem.objects.create(name='Tuition')

    def tearDown(self):
        reset_current_school_id(self.tok)

    def charge(self, student, amount, due):
        return FeeCharge.objects.create(student=student, academic_year=self.year, term=self.term, fee_item=self.item, amount=amount, due_date=due)

    def lines(self, ref_prefix):
        out = {}
        for je in JournalEntry.objects.filter(source_reference__startswith=ref_prefix):
            for l in je.lines.all():
                out[l.account.code] = out.get(l.account.code, (Decimal('0'), Decimal('0')))
                out[l.account.code] = (out[l.account.code][0] + l.debit, out[l.account.code][1] + l.credit)
        return out


class PaymentPlanTests(FinBase):
    def test_schedule_splits_evenly_with_rounding_on_last(self):
        s = build_schedule(Decimal('10000'), 3, date(2028, 1, 31), 'MONTHLY')
        self.assertEqual([a for _, _, a in s], [Decimal('3333.33'), Decimal('3333.33'), Decimal('3333.34')])
        self.assertEqual([d for _, d, _ in s], [date(2028, 1, 31), date(2028, 2, 29), date(2028, 3, 31)])

    def test_overdue_list_plan_creation_and_progress(self):
        self.charge(self.student, Decimal('9000'), timezone.localdate() - timedelta(days=45))
        self.charge(self.other, Decimal('5000'), timezone.localdate() + timedelta(days=20))   # not due yet
        self.staff('bursar1', 'bursar')
        page = self.client.get(reverse('overdue_fees'))
        self.assertContains(page, 'Baraka Mutua')
        self.assertNotContains(page, 'Amina')
        self.assertContains(page, '31–60 days')
        r = self.client.post(reverse('payment_plan_create'), {'student': self.student.pk, 'total_amount': '9000', 'instalments': 3, 'frequency': 'MONTHLY',
                                                              'start_date': (timezone.localdate() - timedelta(days=1)).isoformat(), 'agreed_by': 'Mary Mutua'})
        plan = PaymentPlan.objects.get()
        self.assertEqual(plan.schedule.count(), 3)
        today = timezone.localdate()
        self.assertTrue(plan_progress(plan, today)['behind'])   # first instalment date has already passed
        self.assertContains(self.client.get(reverse('payment_plans')), '#dc26261a')
        Payment.objects.create(student=self.student, term=self.term, receipt_number='R1', amount=Decimal('3000'), payment_date=today)
        pr = plan_progress(plan, today)
        self.assertFalse(pr['behind'])
        self.assertEqual((pr['paid'], pr['outstanding']), (Decimal('3000.00'), Decimal('6000.00')))
        # one active plan per learner; and the plan cannot exceed what is owed
        r = self.client.post(reverse('payment_plan_create'), {'student': self.student.pk, 'total_amount': '500', 'instalments': 2, 'frequency': 'WEEKLY', 'start_date': timezone.localdate().isoformat()})
        self.assertContains(r, 'already has an active payment plan')
        PaymentPlan.objects.all().delete()
        r = self.client.post(reverse('payment_plan_create'), {'student': self.student.pk, 'total_amount': '99999', 'instalments': 2, 'frequency': 'WEEKLY', 'start_date': timezone.localdate().isoformat()})
        self.assertContains(r, 'more than the learner owes')

    def test_teacher_cannot_see_finance_pages(self):
        self.staff('tch10', 'teacher')
        self.assertEqual(self.client.get(reverse('overdue_fees')).status_code, 403)


class FundTests(FinBase):
    def test_receive_spend_transfer_and_restricted_limit(self):
        self.staff('bursar2', 'bursar')
        dev = Fund.objects.create(name='Development', restricted=True)
        gen = Fund.objects.create(name='General')
        base = {'date': '2028-02-01', 'method': 'BANK', 'description': 'Parents donation'}
        self.client.post(reverse('fund_transaction_create'), dict(base, fund=dev.pk, kind='IN', amount='50000'))
        self.assertEqual(dev.balance(), Decimal('50000'))
        self.assertEqual(self.lines('FUND-')['4300'][1], Decimal('50000'))
        r = self.client.post(reverse('fund_transaction_create'), dict(base, fund=dev.pk, kind='OUT', amount='60000', description='Classroom repairs', category='repairs'))
        self.assertContains(r, 'only has KSh 50,000.00')
        self.client.post(reverse('fund_transaction_create'), dict(base, fund=dev.pk, kind='OUT', amount='20000', description='Classroom repairs', category='repairs'))
        self.assertEqual(dev.balance(), Decimal('30000'))
        self.client.post(reverse('fund_transaction_create'), dict(base, fund=dev.pk, kind='TRANSFER_OUT', amount='10000', to_fund=gen.pk, description='Move to general'))
        self.assertEqual((dev.balance(), gen.balance()), (Decimal('20000'), Decimal('10000')))
        self.assertEqual(JournalEntry.objects.filter(source_reference__startswith='FUND-').count(), 2)   # transfers are not posted


class LeaseTests(FinBase):
    def test_finance_lease_schedule_math(self):
        l = Lease(kind='FINANCE', role='LESSEE', start_date=date(2028, 1, 1), end_date=date(2028, 12, 31), payment=Decimal('10000'), frequency='MONTHLY', discount_rate=Decimal('12'))
        pv, lines = build_lease_lines(l)
        self.assertEqual(len(lines), 12)
        self.assertEqual(pv, Decimal('112550.77'))
        self.assertEqual(lines[-1]['closing_balance'], Decimal('0.00'))
        self.assertEqual(sum(x['principal'] for x in lines), pv)

    def test_finance_lease_recognised_and_payment_split(self):
        self.staff('bursar3', 'bursar')
        self.client.post(reverse('leases_home'), {'role': 'LESSEE', 'kind': 'FINANCE', 'asset': 'School bus', 'counterparty': 'Autos Ltd', 'start_date': '2028-01-01', 'end_date': '2028-12-31',
                                                  'payment': '10000', 'frequency': 'MONTHLY', 'deposit': '0', 'discount_rate': '12'})
        lease = Lease.objects.get()
        self.assertTrue(lease.recognised)
        start = self.lines(f'LEASE-{lease.pk}-START')
        self.assertEqual((start['1560'][0], start['2510'][1]), (lease.present_value, lease.present_value))
        line = lease.lines.first()
        self.client.post(reverse('lease_detail', args=[lease.pk]), {'line': line.pk, 'method': 'BANK', 'reference': 'CHQ1'})
        pay = self.lines(f'LEASE-{lease.pk}-1')
        self.assertEqual((pay['2510'][0], pay['5810'][0]), (line.principal, line.interest))
        self.assertEqual(pay['1010'][1] if '1010' in pay else sum(v[1] for k, v in pay.items() if k.startswith('1')), line.payment)
        # a payment cannot be recorded twice
        self.client.post(reverse('lease_detail', args=[lease.pk]), {'line': line.pk, 'method': 'BANK'})
        self.assertEqual(JournalEntry.objects.filter(source_reference=f'LEASE-{lease.pk}-1').count(), 1)

    def test_operating_lease_as_lessor_posts_rental_income(self):
        self.staff('bursar4', 'bursar')
        self.client.post(reverse('leases_home'), {'role': 'LESSOR', 'kind': 'OPERATING', 'asset': 'School canteen', 'counterparty': 'Mama Pima', 'start_date': '2028-01-01', 'end_date': '2028-03-31',
                                                  'payment': '8000', 'frequency': 'MONTHLY', 'deposit': '0', 'discount_rate': '0'})
        lease = Lease.objects.get()
        self.assertEqual(lease.lines.count(), 3)
        self.client.post(reverse('lease_detail', args=[lease.pk]), {'line': lease.lines.first().pk, 'method': 'MPESA'})
        self.assertEqual(self.lines(f'LEASE-{lease.pk}-1')['4160'][1], Decimal('8000'))

    def test_finance_lease_as_lessor_rejected(self):
        self.staff('bursar5', 'bursar')
        r = self.client.post(reverse('leases_home'), {'role': 'LESSOR', 'kind': 'FINANCE', 'asset': 'x', 'counterparty': 'y', 'start_date': '2028-01-01', 'end_date': '2028-12-31', 'payment': '1', 'frequency': 'MONTHLY', 'deposit': '0', 'discount_rate': '0'})
        self.assertContains(r, 'only where the school is the lessee')
        self.assertEqual(Lease.objects.count(), 0)
