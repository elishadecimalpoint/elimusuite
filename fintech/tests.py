import json
from datetime import date
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from academics.tests import Base, PW
from school.models import (
    FeeItem, FeeCharge, Payment, PaymentAllocation, Expense, JournalEntry, LedgerAccount, BankAccount, BankStatementLine,
    TransportRoute, TransportRouteRate, TransportStop, StudentTransportAssignment, TransportInvoice, Book, BookCopy, Loan,
)
from school.gl_services import post_fee_charge, post_payment, post_expense
from school.tenant import set_current_school_id, reset_current_school_id
from . import ipsas
from .models import FinancialPeriod, Budget, BudgetLine, MpesaConfig, MpesaTransaction, StkPushRequest
from .signals import PeriodClosedError


class FinanceBase(Base):
    def ctx(self):
        return _Ctx(self.school.pk)

    def charge(self, amount, student=None):
        with self.ctx():
            item, _ = FeeItem.objects.get_or_create(name='Tuition')
            c = FeeCharge.objects.create(student=student or self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal(amount))
            post_fee_charge(c)
            return c


class _Ctx:
    def __init__(self, pk):
        self.pk = pk

    def __enter__(self):
        self.t = set_current_school_id(self.pk)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


class LedgerAndIpsasTests(FinanceBase):
    def test_expense_posts_to_chosen_cash_account(self):
        with self.ctx():
            e = Expense.objects.create(category='Stationery', description='Chalk', amount=Decimal('500'), payment_method='CASH', date=date(2028, 2, 1))
            entry = JournalEntry.objects.get(source_reference=f'EXP-{e.pk}')
            credit_line = entry.lines.get(credit__gt=0)
            self.assertEqual(credit_line.account.code, '1000')

    def test_closed_period_blocks_posting_and_shows_message(self):
        with self.ctx():
            FinancialPeriod.objects.create(name='Jan 2028', start_date=date(2028, 1, 1), end_date=date(2028, 1, 31), is_closed=True)
            from django.db import transaction
            with self.assertRaises(PeriodClosedError), transaction.atomic():
                Expense.objects.create(category='Utilities', description='Water', amount=Decimal('100'), date=date(2028, 1, 15))
            e2 = Expense.objects.create(category='Utilities', description='Water', amount=Decimal('100'), date=date(2028, 2, 15))
            self.assertTrue(JournalEntry.objects.filter(source_reference=f'EXP-{e2.pk}').exists())
        self.staff('bursar_cp', 'bursar')
        r = self.client.post(reverse('expense_create'), {'date': '2028-01-20', 'category': 'Repairs', 'description': 'Door', 'amount': '50', 'payment_method': 'BANK'},
                             HTTP_REFERER='/finance/expenses/new/', follow=True)
        self.assertContains(r, 'is closed for posting')
        self.assertFalse(Expense.all_objects.filter(description='Door').exists())  # rolled back

    def test_statements_balance_and_present_advances_as_liability(self):
        self.charge('10000')
        with self.ctx():
            p = Payment.objects.create(student=self.student, term=self.term, receipt_number='R1', amount=Decimal('12000'), payment_date=date(2028, 2, 2), method='MPESA')
            Expense.objects.create(category='Salaries', description='Feb wages', amount=Decimal('3000'), payment_method='BANK', date=date(2028, 2, 28))
            LedgerAccount.objects.create(code='4200', name='Government capitation grants', account_type='INCOME')
            perf = ipsas.financial_performance(date(2026, 1, 1), date(2028, 12, 31))
            self.assertEqual(perf['total_revenue'], Decimal('10000'))
            self.assertEqual(perf['total_expenses'], Decimal('3000'))
            self.assertEqual(perf['surplus'], Decimal('7000'))
            self.assertEqual(perf['expenses'][0]['code'], 'EXP_EMPLOYEE')
            pos = ipsas.financial_position(date(2028, 12, 31))
            self.assertTrue(pos['balanced'])
            self.assertEqual(pos['student_advance'], Decimal('2000'))
            self.assertEqual(pos['net_assets'], Decimal('7000'))
            cash = ipsas.cash_flow(date(2026, 1, 1), date(2028, 12, 31))
            self.assertTrue(cash['reconciles'])
            self.assertEqual(cash['closing'], Decimal('9000'))
            labels = {r['label']: r['amount'] for r in cash['rows']}
            self.assertEqual(labels['Fees and other charges received from learners'], Decimal('12000'))
            self.assertEqual(labels['Payments to employees'], Decimal('-3000'))
            self.assertTrue(ipsas.changes_in_net_assets(date(2026, 1, 1), date(2028, 12, 31))['reconciles'])
        self.staff('princ_fs', 'principal')
        page = self.client.get(reverse('ipsas_statements') + '?start=2026-01-01&end=2028-12-31')
        self.assertContains(page, 'Statement of Financial Position')
        self.assertContains(page, '7,000.00')
        xl = self.client.get(reverse('ipsas_statements') + '?start=2028-01-01&end=2028-12-31&export=xlsx')
        self.assertEqual(xl['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_budget_vs_actual_and_revision(self):
        self.charge('8000')
        self.staff('bursar_b', 'bursar')
        income = LedgerAccount.all_objects.get(school=self.school, code='4000')
        r = self.client.post(reverse('budget_list'), {'action': 'budget', 'name': 'FY 2028', 'start_date': '2026-01-01', 'end_date': '2028-12-31'})
        b = Budget.all_objects.get(name='FY 2028')
        self.client.post(reverse('budget_detail', args=[b.pk]), {f'amt_{income.pk}': '10000'})
        self.client.post(reverse('budget_detail', args=[b.pk]), {'action': 'approve'})
        self.client.post(reverse('budget_detail', args=[b.pk]), {f'amt_{income.pk}': '9000'})
        line = BudgetLine.all_objects.get(budget=b)
        self.assertEqual((line.original_amount, line.final_amount), (Decimal('10000'), Decimal('9000')))
        b.refresh_from_db()
        self.assertEqual(b.status, 'REVISED')
        with self.ctx():
            bva = ipsas.budget_vs_actual(b)
        self.assertEqual(bva['income']['actual'], Decimal('8000'))
        self.assertEqual(bva['income']['variance'], Decimal('1000'))

    def test_teacher_cannot_see_statements(self):
        self.staff('t_fs', 'teacher')
        self.assertEqual(self.client.get(reverse('ipsas_statements')).status_code, 403)


class MpesaTests(FinanceBase):
    def setUp(self):
        with self.ctx():
            self.config = MpesaConfig.objects.create(shortcode='174379', active=True)
            self.config.set_secret('consumer_key', 'k'); self.config.set_secret('consumer_secret', 's'); self.config.set_secret('passkey', 'p')
            self.config.save()

    def c2b(self, trans_id, amount, ref, token=None):
        payload = {'TransactionType': 'Pay Bill', 'TransID': trans_id, 'TransTime': '20280210103000', 'TransAmount': str(amount),
                   'BusinessShortCode': '174379', 'BillRefNumber': ref, 'MSISDN': '2547XXXXX123', 'FirstName': 'MARY', 'LastName': 'MUTUA'}
        return self.client.post(f'/payments/callback/{token or self.config.callback_token}/c2b/confirm/', json.dumps(payload), content_type='application/json')

    def test_secrets_are_encrypted_at_rest(self):
        self.assertNotIn('p', self.config.passkey_enc[:1] if False else '')
        self.assertNotEqual(self.config.passkey_enc, 'p')
        self.assertEqual(self.config.get_secret('passkey'), 'p')

    def test_c2b_confirmation_creates_allocated_receipt_once(self):
        charge = self.charge('5000')
        r = self.c2b('SBX1AB2CD3', 3000, 'adm/2026/0150')
        self.assertEqual(r.json()['ResultCode'], 0)
        txn = MpesaTransaction.all_objects.get(trans_id='SBX1AB2CD3')
        self.assertEqual(txn.status, 'RECEIPTED')
        pay = txn.payment
        self.assertEqual((pay.method, pay.reference, pay.amount), ('MPESA', 'SBX1AB2CD3', Decimal('3000')))
        self.assertEqual(PaymentAllocation.all_objects.get(payment=pay).charge, charge)
        self.assertTrue(JournalEntry.all_objects.filter(source_type='FEE_RECEIPT', source_reference=pay.receipt_number).exists())
        self.c2b('SBX1AB2CD3', 3000, 'adm/2026/0150')  # Safaricom retries
        self.assertEqual(Payment.all_objects.filter(reference='SBX1AB2CD3').count(), 1)

    def test_loose_account_number_matching_and_unmatched_queue(self):
        self.c2b('SBX9', 100, '0150')  # last digits typed
        self.assertEqual(MpesaTransaction.all_objects.get(trans_id='SBX9').status, 'RECEIPTED')
        self.c2b('SBX10', 200, 'school fees')
        txn = MpesaTransaction.all_objects.get(trans_id='SBX10')
        self.assertEqual(txn.status, 'UNMATCHED')
        self.staff('bursar_m', 'bursar')
        self.client.post(reverse('mpesa_home'), {'action': 'match', 'txn': txn.pk, 'admission': 'ADM/2026/0151'})
        txn.refresh_from_db()
        self.assertEqual(txn.status, 'RECEIPTED')
        self.assertEqual(txn.student, self.other)

    def test_bad_token_and_ip_allowlist(self):
        self.assertEqual(self.c2b('X1', 10, 'x', token='wrong-token').status_code, 404)
        with mock.patch.dict('os.environ', {'MPESA_ALLOWED_IPS': '196.201.214.200'}):
            self.assertEqual(self.c2b('X2', 10, 'x').status_code, 403)
        self.assertFalse(MpesaTransaction.all_objects.filter(trans_id__in=['X1', 'X2']).exists())

    def test_stk_push_and_callback(self):
        captured = {}

        def fake_http(method, url, headers=None, body=None, timeout=30):
            if 'oauth' in url:
                return {'access_token': 'tok'}
            captured.update(body)
            return {'ResponseCode': '0', 'MerchantRequestID': 'M1', 'CheckoutRequestID': 'ws_CO_1', 'CustomerMessage': 'Success'}
        self.client.force_login(self.parent_user)
        with mock.patch('fintech.mpesa._http', side_effect=fake_http):
            self.client.post(reverse('portal_fees'), {'student': self.student.pk, 'phone': '0712345678', 'amount': '1500'})
            self.client.post(reverse('portal_fees'), {'student': self.other.pk, 'phone': '0712345678', 'amount': '1500'})  # not my child
        self.assertEqual(captured['PhoneNumber'], '254712345678')
        self.assertEqual(captured['AccountReference'], 'ADM/2026/015')
        self.assertEqual(StkPushRequest.all_objects.count(), 1)
        cb = {'Body': {'stkCallback': {'MerchantRequestID': 'M1', 'CheckoutRequestID': 'ws_CO_1', 'ResultCode': 0, 'ResultDesc': 'ok',
                                       'CallbackMetadata': {'Item': [{'Name': 'Amount', 'Value': 1500}, {'Name': 'MpesaReceiptNumber', 'Value': 'SBXSTK1'},
                                                                     {'Name': 'TransactionDate', 'Value': 20280210110000}, {'Name': 'PhoneNumber', 'Value': 254712345678}]}}}}
        self.client.post(f'/payments/callback/{self.config.callback_token}/stk/', json.dumps(cb), content_type='application/json')
        req = StkPushRequest.all_objects.get()
        self.assertEqual(req.status, 'SUCCESS')
        self.assertEqual(Payment.all_objects.get(reference='SBXSTK1').student, self.student)
        self.assertContains(self.client.get(reverse('portal_fees')), 'SBXSTK1')

    def test_bank_statement_import_matches_by_reference_and_skips_duplicates(self):
        with self.ctx():
            acct = BankAccount.objects.create(name='KCB Main')
            p = Payment.objects.create(student=self.student, term=self.term, receipt_number='R9', amount=Decimal('2500'), method='BANK', reference='FT2801XYZ', payment_date=date(2028, 2, 3))
        self.staff('bursar_bank', 'bursar')
        csv_data = b'Date,Narration,Reference,Credit,Debit\n03/02/2028,Fees B Mutua,FT2801XYZ,2500,\n04/02/2028,Bank charges,,,150\n'
        self.client.post(reverse('bank_import'), {'account': acct.pk, 'file': SimpleUploadedFile('s.csv', csv_data)})
        lines = BankStatementLine.all_objects.filter(account=acct)
        self.assertEqual(lines.count(), 2)
        self.assertEqual(lines.get(amount_signed=Decimal('2500')).matched_payment, p)
        self.assertEqual(lines.get(amount_signed=Decimal('-150')).reconciled, False)
        self.client.post(reverse('bank_import'), {'account': acct.pk, 'file': SimpleUploadedFile('s.csv', csv_data)})
        self.assertEqual(BankStatementLine.all_objects.filter(account=acct).count(), 2)


class TransportAndLibraryTests(FinanceBase):
    def test_pickup_stop_price_overrides_route_rate(self):
        with self.ctx():
            route = TransportRoute.objects.create(code='R1', name='Town')
            TransportRouteRate.objects.create(route=route, academic_year=self.year, term=self.term, amount=Decimal('6000'))
            far = TransportStop.objects.create(route=route, name='Far end', term_amount=Decimal('9000'))
            StudentTransportAssignment.objects.create(student=self.student, route=route, pickup_stop=far, academic_year=self.year, start_date=date(2028, 1, 5))
            StudentTransportAssignment.objects.create(student=self.other, route=route, academic_year=self.year, start_date=date(2028, 1, 5))
        self.staff('bursar_tr', 'bursar')
        self.client.post(reverse('transport_generate_invoices'), {'academic_year': self.year.pk, 'term': self.term.pk})
        self.assertEqual(TransportInvoice.all_objects.get(student=self.student).amount_due, Decimal('9000'))
        self.assertEqual(TransportInvoice.all_objects.get(student=self.other).amount_due, Decimal('6000'))

    def test_library_fine_billed_to_fees(self):
        with self.ctx():
            book = Book.objects.create(title='Blossoms of the Savannah')
            copy = BookCopy.objects.create(book=book, accession_number='LIB001')
            loan = Loan.objects.create(copy=copy, student=self.student, due_date=date(2028, 1, 10), returned_at=date(2028, 1, 20), fine_amount=Decimal('100'))
        self.staff('bursar_lib', 'bursar')
        self.assertEqual(self.client.post(reverse('library_fines'), {'action': 'bill', 'loan': loan.pk}).status_code, 403)  # bursar lacks library.manage
        self.client.logout()
        from school.models import SchoolMembership, SchoolRole
        user = self.staff('lib_bursar', 'librarian')
        SchoolMembership.objects.get(user=user).roles.add(SchoolRole.objects.get(school=self.school, code='bursar'))
        self.client.post(reverse('library_fines'), {'action': 'bill', 'loan': loan.pk})
        charge = FeeCharge.all_objects.get(student=self.student, fee_item__name='Library fine')
        self.assertEqual(charge.amount, Decimal('100'))
        self.client.post(reverse('library_fines'), {'action': 'bill', 'loan': loan.pk})
        self.assertEqual(FeeCharge.all_objects.filter(fee_item__name='Library fine').count(), 1)
