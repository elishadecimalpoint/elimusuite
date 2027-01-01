"""Regression tests for the documented KCB Buni IPN field mapping."""
from decimal import Decimal

from django.test import SimpleTestCase

from .banks import normalise, student_ref


class KCBNotificationTests(SimpleTestCase):
    def setUp(self):
        self.payload = {
            "transactionReference": "KCB202701010001",
            "requestId": "REQ-1001",
            "channelCode": "RTGS",
            "timestamp": "2027-01-01T09:30:00Z",
            "transactionAmount": "12500.00",
            "currency": "KES",
            "customerReference": "ADM/2027/0042",
            "customerName": "Sample Parent",
            "customerMobileNumber": "254712345678",
            "balance": "50000.00",
            "narration": "School fees",
            "creditAccountIdentifier": "1234567890",
            "organizationShortCode": "123456",
            "tillNumber": "",
        }

    def test_documented_kcb_fields_are_normalised(self):
        result = normalise("KCB", self.payload)
        self.assertEqual(result["reference"], "KCB202701010001")
        self.assertEqual(result["amount"], Decimal("12500.00"))
        self.assertEqual(result["bill_ref"], "ADM/2027/0042")
        self.assertEqual(result["payer_name"], "Sample Parent")
        self.assertEqual(result["payer_phone"], "254712345678")
        self.assertEqual(result["mode"], "RTGS")

    def test_customer_reference_can_be_converted_to_learner_reference(self):
        self.assertEqual(student_ref(self.payload["customerReference"]), "ADM/2027/0042")

    def test_missing_transaction_reference_is_rejected(self):
        payload = dict(self.payload)
        payload.pop("transactionReference")
        with self.assertRaisesRegex(Exception, "No transaction reference"):
            normalise("KCB", payload)

    def test_non_positive_amount_is_rejected(self):
        payload = dict(self.payload, transactionAmount="0")
        with self.assertRaisesRegex(Exception, "Amount must be positive"):
            normalise("KCB", payload)

    def test_non_kes_currency_is_rejected(self):
        payload = dict(self.payload, currency="USD")
        with self.assertRaisesRegex(Exception, "currency must be KES"):
            normalise("KCB", payload)

    def test_missing_currency_is_rejected(self):
        payload = dict(self.payload)
        payload.pop("currency")
        with self.assertRaisesRegex(Exception, "currency must be KES"):
            normalise("KCB", payload)

    def test_missing_timestamp_is_rejected(self):
        payload = dict(self.payload)
        payload.pop("timestamp")
        with self.assertRaisesRegex(Exception, "missing its transaction timestamp"):
            normalise("KCB", payload)


class KCBPhoneTests(SimpleTestCase):
    def test_normalises_kenyan_mobile_numbers(self):
        from .kcb import normalise_phone
        self.assertEqual(normalise_phone("0712 345 678"), "254712345678")
        self.assertEqual(normalise_phone("+254 712 345 678"), "254712345678")
        self.assertEqual(normalise_phone("112345678"), "254112345678")

    def test_rejects_invalid_mobile_number(self):
        from .kcb import KCBError, normalise_phone
        with self.assertRaises(KCBError):
            normalise_phone("0201234567")
