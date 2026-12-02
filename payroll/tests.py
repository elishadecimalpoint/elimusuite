from decimal import Decimal

from django.urls import reverse

from academics.tests import Base
from school.models import StaffMember, JournalEntry
from school.tenant import set_current_school_id, reset_current_school_id
from .calc import compute
from .models import PayrollSettings, PayProfile, PayComponent, PayrollRun, Payslip


class Ctx:
    def __init__(self, pk): self.pk = pk
    def __enter__(self): self.t = set_current_school_id(self.pk)
    def __exit__(self, *a): reset_current_school_id(self.t)


class PayrollTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.cook = StaffMember.objects.create(full_name='Grace Cook', staff_number='S1', role='Cook')
            cls.bom = StaffMember.objects.create(full_name='Peter BOM', staff_number='S2', role='Teacher')
            cls.p1 = PayProfile.objects.create(staff=cls.cook, category='SUPPORT', basic_salary=Decimal('18000'))
            cls.p2 = PayProfile.objects.create(staff=cls.bom, category='BOM', basic_salary=Decimal('90000'), payment_method='BANK', bank_name='KCB')
            PayComponent.objects.create(profile=cls.p2, kind='ALLOWANCE', name='House allowance', amount=Decimal('10000'))
            PayComponent.objects.create(profile=cls.p2, kind='DEDUCTION', name='SACCO', amount=Decimal('2000'))

    def test_kenya_2026_example_100k(self):
        with Ctx(self.school.pk):
            s = PayrollSettings.load()
            slip = Payslip(profile=self.p2, basic=Decimal('90000'), allowances=[{'name': 'House', 'amount': '10000', 'taxable': True}], other_deductions=[])
            compute(slip, s)
            self.assertEqual(slip.gross, Decimal('100000.00'))
            self.assertEqual(slip.nssf, Decimal('6000.00'))
            self.assertEqual(slip.shif, Decimal('2750.00'))
            self.assertEqual(slip.housing_levy, Decimal('1500.00'))
            self.assertEqual(slip.taxable_pay, Decimal('89750.00'))
            self.assertEqual(slip.paye, Decimal('19308.35'))
            # low earner: no PAYE, SHIF minimum logic, NSSF 6%
            low = compute(Payslip(profile=self.p1, basic=Decimal('18000'), allowances=[], other_deductions=[]), s)
            self.assertEqual(low.paye, Decimal('0.00'))
            self.assertEqual(low.nssf, Decimal('1080.00'))
            self.assertEqual(low.shif, Decimal('495.00'))

    def test_run_approve_pay_posts_ledger_and_exports(self):
        self.staff('bursar1', 'bursar')
        r = self.client.post(reverse('payroll_home'), {'year': 2028, 'month': 3})
        with Ctx(self.school.pk):
            run = PayrollRun.objects.get(year=2028, month=3)
            self.assertEqual(run.payslips.count(), 2)
            slip = run.payslips.get(profile=self.p2)
            self.assertEqual(slip.net, slip.gross - slip.total_deductions)
            self.assertIn('SACCO', str(slip.other_deductions))
        # one-off overtime
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'extra', 'slip': slip.pk, 'kind': 'ALLOWANCE', 'name': 'Overtime', 'amount': '1500', 'taxable': '1'})
        with Ctx(self.school.pk):
            self.assertEqual(Payslip.objects.get(pk=slip.pk).gross, Decimal('101500.00'))
        # bursar cannot approve
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'approve'})
        with Ctx(self.school.pk):
            self.assertEqual(PayrollRun.objects.get(pk=run.pk).status, 'DRAFT')
        self.staff('principal1', 'principal')
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'approve'})
        self.staff('bursar2', 'bursar')
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'paid', 'paid_from': 'BANK'})
        with Ctx(self.school.pk):
            run.refresh_from_db()
            self.assertEqual(run.status, 'PAID')
            je = JournalEntry.objects.get(source_type='PAYROLL')
            self.assertTrue(je.is_balanced)
        for kind, ctype in (('payslips', 'application/pdf'), ('register', 'application/pdf'), ('excel', 'spreadsheetml')):
            r = self.client.get(reverse('payroll_export', args=[run.pk, kind]))
            self.assertIn(ctype, r['Content-Type'])
        for name in ('payroll_staff', 'payroll_settings'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(reverse('payroll_profile_edit', args=[self.p2.pk])).status_code, 200)

    def test_teacher_has_no_payroll_access(self):
        self.staff('t1', 'teacher')
        self.assertEqual(self.client.get(reverse('payroll_home')).status_code, 403)
        self.assertEqual(self.client.get(reverse('my_payslips')).status_code, 200)


class ManualStatutoryTests(PayrollTests):
    def test_entered_paye_sha_nhif_amounts_including_zero(self):
        with Ctx(self.school.pk):
            p = self.p2
            p.paye_amount, p.shif_amount, p.nhif_amount = Decimal('0'), Decimal('1700'), Decimal('500')
            p.save()
            s = PayrollSettings.load()
            slip = compute(Payslip(profile=p, basic=Decimal('100000'), allowances=[], other_deductions=[]), s)
            self.assertEqual(slip.paye, Decimal('0.00'))
            self.assertEqual(slip.shif, Decimal('1700.00'))
            self.assertEqual(slip.nhif, Decimal('500.00'))
            self.assertEqual(slip.net, slip.gross - slip.nssf - Decimal('1700') - Decimal('500') - slip.housing_levy)

    def test_month_amounts_entered_on_run_page(self):
        self.staff('bursar9', 'bursar')
        self.client.post(reverse('payroll_home'), {'year': 2028, 'month': 4})
        with Ctx(self.school.pk):
            run = PayrollRun.objects.get(year=2028, month=4)
            slip = run.payslips.get(profile=self.p1)
        self.assertContains(self.client.get(reverse('payroll_run', args=[run.pk]) + '?statutory=1'), 'PAYE, SHA, NHIF and NSSF')
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'statutory', f'paye_{slip.pk}': '250', f'nhif_{slip.pk}': '0', f'shif_{slip.pk}': ''})
        with Ctx(self.school.pk):
            slip.refresh_from_db()
            self.assertEqual(slip.paye, Decimal('250.00'))
            self.assertEqual(slip.nhif, Decimal('0.00'))
            self.assertEqual(slip.shif, Decimal('495.00'))        # blank → calculated
        r = self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'statutory', f'paye_{slip.pk}': '-5'}, follow=True)
        self.assertContains(r, 'must be 0 or more')
        r = self.client.get(reverse('payroll_export', args=[run.pk, 'payslips']) + f'?slip={slip.pk}')
        self.assertTrue(r.content.startswith(b'%PDF'))


class PayrollExtrasTests(PayrollTests):
    def _run_and_pay(self, month):
        self.staff(f'bur{month}', 'bursar')
        self.client.post(reverse('payroll_home'), {'year': 2028, 'month': month})
        with Ctx(self.school.pk):
            run = PayrollRun.objects.get(year=2028, month=month)
        self.staff(f'pri{month}', 'principal')
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'approve'})
        self.staff(f'bur{month}b', 'bursar')
        self.client.post(reverse('payroll_run', args=[run.pk]), {'action': 'paid', 'paid_from': 'BANK'})
        return run

    def test_loan_deducted_and_ledgered_until_cleared(self):
        from .models import StaffLoan
        self.staff('burL', 'bursar')
        self.client.post(reverse('payroll_loans'), {'profile': self.p1.pk, 'kind': 'ADVANCE', 'description': 'School fees', 'principal': '5000', 'interest': '0',
                                                   'instalment': '3000', 'start': '2028-03-01'})
        with Ctx(self.school.pk):
            loan = StaffLoan.objects.get(profile=self.p1)
        run = self._run_and_pay(3)
        with Ctx(self.school.pk):
            slip = run.payslips.get(profile=self.p1)
            self.assertTrue(any(d.get('loan') == loan.pk and d['amount'] == '3000.00' for d in slip.other_deductions))
            self.assertEqual(loan.balance, Decimal('2000'))
        self._run_and_pay(4)
        with Ctx(self.school.pk):
            loan.refresh_from_db()
            self.assertEqual(loan.balance, Decimal('0'))
            self.assertEqual(loan.status, 'CLEARED')
        self.assertEqual(self.client.get(reverse('payroll_loan', args=[loan.pk])).status_code, 200)

    def test_p9_and_bank_files(self):
        with Ctx(self.school.pk):
            self.p2.account_number, self.p2.bank_code, self.p2.branch_code, self.p2.kra_pin = '1100223344', '01', '091', 'A001234567Z'
            self.p2.save()
            self.p1.payment_method, self.p1.mpesa_phone = 'MPESA', '0712345678'
            self.p1.save()
        run = self._run_and_pay(3)
        r = self.client.get(reverse('payroll_export', args=[run.pk, 'eft']))
        body = r.content.decode('utf-8-sig')
        self.assertIn('1100223344', body)
        self.assertIn('Peter BOM', body)
        self.assertNotIn('Grace Cook', body)
        r = self.client.get(reverse('payroll_export', args=[run.pk, 'mpesa']))
        self.assertIn('254712345678', r.content.decode('utf-8-sig'))
        r = self.client.get(reverse('payroll_p9') + '?year=2028')
        self.assertContains(r, 'A001234567Z')
        r = self.client.get(reverse('payroll_p9') + f'?year=2028&pdf=1&profile={self.p2.pk}')
        self.assertEqual(r['Content-Type'], 'application/pdf')
