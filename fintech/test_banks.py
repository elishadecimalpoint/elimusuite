import json
from decimal import Decimal

from django.urls import reverse

from academics.tests import Base
from school.models import Payment, FeeItem, FeeCharge
from school.tenant import set_current_school_id, reset_current_school_id
from .models import BankChannel, BankTransaction


class Ctx:
    def __init__(self, pk): self.pk = pk
    def __enter__(self): self.t = set_current_school_id(self.pk)
    def __exit__(self, *a): reset_current_school_id(self.t)


class BankTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.eq = BankChannel.objects.create(bank='EQUITY', account_name='Hillside Academy', account_number='0123456789', api_enabled=True)
            cls.kcb = BankChannel.objects.create(bank='KCB', account_name='Hillside Academy', account_number='1100223344', api_enabled=True)
            cls.kcb.set_secret('ipn_secret', 'kcb-test-secret')
            cls.kcb.save()
            cls.coop = BankChannel.objects.create(bank='COOP', account_name='Hillside', account_number='0112233', api_enabled=True)
            cls.coop.set_secret('ipn_secret', 's3cret')
            cls.coop.save()
            FeeCharge.objects.create(student=cls.student, academic_year=cls.year, term=cls.term, fee_item=FeeItem.objects.create(name='Tuition'), amount=Decimal('9000'))

    def ipn(self, ch, body, **headers):
        return self.client.post(reverse('bank_ipn', args=[ch.ipn_token]), data=json.dumps(body), content_type='application/json', **headers)

    def test_equity_jenga_ipn_receipts_and_is_idempotent(self):
        body = {'callbackType': 'IPN', 'customer': {'name': 'Mary Mutua', 'mobileNumber': '254700000000', 'reference': ''},
                'transaction': {'date': '2028-01-20 10:15:00', 'reference': 'EQ123456', 'paymentMode': 'MPESA', 'amount': '5000',
                                'billNumber': '0123456789#ADM/2026/0150', 'status': 'SUCCESS'}, 'bank': {'reference': 'FT1', 'transactionType': 'C', 'account': '0123456789'}}
        r = self.ipn(self.eq, body)
        self.assertEqual(r.json()['statusCode'], '0')
        self.ipn(self.eq, body)
        with Ctx(self.school.pk):
            t = BankTransaction.objects.get(reference='EQ123456')
            self.assertEqual(t.status, 'RECEIPTED')
            self.assertEqual(t.student, self.student)
            self.assertEqual(Payment.objects.filter(reference='EQ123456', method='BANK').count(), 1)

    def test_kcb_buni_unmatched_then_matched_by_bursar(self):
        body = {'transactionReference': 'KCB9988', 'requestId': 'r1', 'channelCode': '202', 'timestamp': '2028-01-21T08:00:00',
                'transactionAmount': '2500.00', 'currency': 'KES', 'customerReference': 'unknown-child', 'customerName': 'Peter', 'customerMobileNumber': '254711'}
        r = self.ipn(self.kcb, body, HTTP_X_IPN_SECRET='kcb-test-secret')
        self.assertEqual(r.json()['transactionID'], 'KCB9988')
        with Ctx(self.school.pk):
            t = BankTransaction.objects.get(reference='KCB9988')
            self.assertEqual(t.status, 'UNMATCHED')
        self.staff('bursar', 'bursar')
        self.client.post(reverse('bank_txn_match', args=[t.pk]), {'admission': 'ADM/2026/0151'})
        with Ctx(self.school.pk):
            t.refresh_from_db()
            self.assertEqual(t.student, self.other)
            self.assertEqual(t.status, 'RECEIPTED')

    def test_coop_secret_required_and_bad_token(self):
        body = {'MessageReference': 'M1', 'TransactionId': 'CP77', 'Amount': '1000', 'PaymentRef': 'ADM/2026/0150', 'AcctNo': '0112233'}
        self.assertEqual(self.ipn(self.coop, body).status_code, 403)
        self.assertEqual(self.ipn(self.coop, body, HTTP_X_IPN_SECRET='s3cret').status_code, 200)
        r = self.client.post('/payments/callback/bank/not-a-token/', data='{}', content_type='application/json')
        self.assertEqual(r.status_code, 404)

    def test_setup_page_and_parent_sees_bank(self):
        self.staff('bursar2', 'bursar')
        r = self.client.get(reverse('bank_channels'))
        self.assertContains(r, '/payments/callback/bank/')
        r = self.client.post(reverse('bank_channels'), {'bank': 'NCBA', 'account_name': 'Hillside', 'account_number': '777', 'show_to_parents': 'on',
                                                        'environment': 'sandbox', 'auto_receipt': 'on', 'active': 'on', 'api_key': 'k'})
        with Ctx(self.school.pk):
            ch = BankChannel.objects.get(bank='NCBA')
            self.assertEqual(ch.get_secret('api_key'), 'k')
        self.client.force_login(self.parent_user)
        self.assertContains(self.client.get(reverse('portal_fees')), 'account <strong>777</strong>')
