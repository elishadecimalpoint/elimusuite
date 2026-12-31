import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from academics.tests import Base, PW
from school.models import SchoolProfile, SchoolMembership, SchoolRole
from school.access_control import ensure_default_roles
from .models import Collection, ResourceFile, MembershipPlan, Membership, MembershipPayment, SchoolLicence, LibrarySettings, DownloadLog

User = get_user_model()
PDF = b'%PDF-1.4\n%demo\n'


@override_settings(MEDIA_ROOT='/tmp/elimu-test-media')
class LibraryBase(Base):
    def setUp(self):
        super().setUp()
        # These tests cover the paid-membership mode, which a library owner can still switch back on.
        from resources.models import LibrarySettings
        cfg = LibrarySettings.load()
        cfg.free_membership = False
        cfg.save()
        self.plan = MembershipPlan.objects.get(days=30, active=True)
        self.free = Collection.objects.create(title='Grade 9 Exams Term 1 2027', rtype='EXAM', level='G9', year=2027, term=1, access='FREE')
        self.free_file = ResourceFile.objects.create(collection=self.free, title='Maths paper', file=SimpleUploadedFile('m.pdf', PDF), size=len(PDF))
        self.paid = Collection.objects.create(title='Grade 9 County Mocks 2027', rtype='MOCK', level='G9', year=2027, access='MEMBERS', featured=True)
        self.paid_file = ResourceFile.objects.create(collection=self.paid, title='Chemistry P1', file=SimpleUploadedFile('c.pdf', PDF), size=len(PDF))
        self.sample = ResourceFile.objects.create(collection=self.paid, title='Sample', file=SimpleUploadedFile('s.pdf', PDF), free_preview=True)

    def member(self, username='reader', days=30):
        u = User.objects.create_user(username, password=PW)
        Membership.grant(u, MembershipPlan.objects.get(days=days, active=True))
        return u


class PublicLibraryTests(LibraryBase):
    def test_default_plans_seeded(self):
        self.assertEqual(list(MembershipPlan.objects.filter(active=True).values_list('price', flat=True)), [Decimal('25'), Decimal('200'), Decimal('600'), Decimal('1000')])

    def test_anonymous_can_browse_and_download_free_only(self):
        r = self.client.get(reverse('resource_home'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Grade 9 Exams Term 1 2027')
        self.assertContains(r, 'Grade 9 County Mocks 2027')
        self.assertEqual(self.client.get(reverse('resource_level_type', args=['G9', 'EXAM'])).status_code, 200)
        self.assertContains(self.client.get(reverse('resource_browse'), {'q': 'county mocks'}), 'Grade 9 County Mocks')
        r = self.client.get(reverse('resource_download', args=[self.free_file.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(b''.join(r.streaming_content), PDF)
        r = self.client.get(reverse('resource_download', args=[self.paid_file.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse('resource_join'), r.url)
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.sample.pk])).status_code, 200)  # free sample
        page = self.client.get(self.paid.get_absolute_url())
        self.assertContains(page, 'This is a member collection')
        self.assertEqual(DownloadLog.objects.count(), 2)

    def test_uploaded_files_are_not_served_from_media(self):
        self.assertEqual(self.client.get('/media/' + self.paid_file.file.name).status_code, 404)

    def test_member_downloads_and_renewal_extends(self):
        u = self.member()
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 200)
        first_expiry = Membership.objects.get(user=u).expires_at
        m2 = Membership.grant(u, self.plan)
        self.assertEqual(m2.starts_at, first_expiry)
        self.assertEqual(m2.expires_at, first_expiry + timedelta(days=30))
        r = self.client.get(reverse('resource_account'))
        self.assertContains(r, 'Active')

    def test_expired_member_is_locked_out(self):
        u = self.member()
        Membership.objects.filter(user=u).update(expires_at=timezone.now() - timedelta(minutes=1))
        self.client.force_login(u)
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 302)

    def test_library_member_without_school_lands_in_library(self):
        u = User.objects.create_user('lonely', password=PW)
        self.client.force_login(u)
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, '/resources/')


class SchoolAccessTests(LibraryBase):
    def test_school_licence_gives_staff_and_learners_access(self):
        self.staff('teacher_lib', 'teacher')
        # teachers registered by the school use the library free (v3.6)
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 200)
        self.client.force_login(self.student_user)  # learner linked through Student record: needs a licence
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 302)
        SchoolLicence.objects.create(school=self.school, expires_on=timezone.localdate() + timedelta(days=30))
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 200)

    def test_school_collections_are_private_to_the_school(self):
        own = Collection.objects.create(title='Our Grade 7 notes', rtype='NOTES', level='G7', school=self.school, access='FREE', shared=False)
        f = ResourceFile.objects.create(collection=own, title='Notes', file=SimpleUploadedFile('n.pdf', PDF))
        other = SchoolProfile.objects.create(name='Other School', status='ACTIVE', payment_status='VERIFIED')
        ensure_default_roles(other)
        outsider = User.objects.create_user('outsider', password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=other, user=outsider)
        m.roles.add(SchoolRole.objects.get(school=other, code='teacher'))
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(own.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(reverse('resource_download', args=[f.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('resource_home')), 'Our Grade 7 notes')
        self.staff('insider', 'teacher')
        self.assertEqual(self.client.get(reverse('resource_download', args=[f.pk])).status_code, 200)

    def test_school_admin_uploads_school_collection_teacher_cannot(self):
        self.staff('t_up', 'teacher')
        self.assertEqual(self.client.get(reverse('resource_manage_new')).status_code, 403)
        self.staff('admin_up', 'school-admin')
        r = self.client.post(reverse('resource_manage_new'), {
            'c-title': 'Grade 8 Term 2 Schemes', 'c-rtype': 'SCHEME', 'c-level': 'G8', 'c-year': '2027', 'c-term': '2', 'c-published': 'on',
            'f-files': [SimpleUploadedFile('Maths_Scheme.docx', b'PK demo'), SimpleUploadedFile('English-Scheme.pdf', PDF)], 'f-kind': 'NOTES'})
        self.assertEqual(r.status_code, 302)
        c = Collection.objects.get(title='Grade 8 Term 2 Schemes')
        self.assertEqual(c.school, self.school)
        self.assertEqual(sorted(c.files.values_list('title', flat=True)), ['English Scheme', 'Maths Scheme'])
        bad = self.client.post(reverse('resource_manage_edit', args=[c.pk]), {
            'c-title': c.title, 'c-rtype': 'SCHEME', 'c-level': 'G8', 'c-year': '2027', 'c-term': '2', 'f-files': [SimpleUploadedFile('x.exe', b'MZ')], 'f-kind': 'NOTES'})
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(c.files.count(), 2)
        # cannot edit platform collections
        self.assertEqual(self.client.get(reverse('resource_manage_edit', args=[self.paid.pk])).status_code, 404)


class MembershipPaymentTests(LibraryBase):
    def setUp(self):
        super().setUp()
        cfg = LibrarySettings.load()
        cfg.shortcode, cfg.mpesa_active = '174379', True
        cfg.set_secret('consumer_key', 'k'); cfg.set_secret('consumer_secret', 's'); cfg.set_secret('passkey', 'p')
        cfg.save()
        self.cfg = cfg

    def _callback(self, checkout, code=0, amount=200, receipt='TKL3ABC12X', phone=254712345678):
        body = {'Body': {'stkCallback': {'CheckoutRequestID': checkout, 'ResultCode': code, 'ResultDesc': 'ok',
                'CallbackMetadata': {'Item': [{'Name': 'Amount', 'Value': amount}, {'Name': 'MpesaReceiptNumber', 'Value': receipt}, {'Name': 'PhoneNumber', 'Value': phone}]}}}}
        return self.client.post(reverse('resource_mpesa_callback', args=[self.cfg.callback_token]), json.dumps(body), content_type='application/json')

    @mock.patch('resources.payments.access_token', return_value='tok')
    @mock.patch('resources.payments._http', return_value={'ResponseCode': '0', 'CheckoutRequestID': 'ws_CO_1', 'MerchantRequestID': 'm1', 'CustomerMessage': 'Success'})
    def test_signup_pay_callback_activates_and_recovery_works(self, http, tok):
        r = self.client.post(reverse('resource_join'), {'plan': self.plan.pk, 'phone': '0712345678', 'full_name': 'Jane Teacher', 'username': 'janet@school.example',
                                                        'email': 'j@example.com', 'password': 'Str0ng-pass-2027'})
        self.assertEqual(r.status_code, 302)
        pay = MembershipPayment.objects.get()
        self.assertEqual(pay.phone, '254712345678')
        self.assertEqual(http.call_args[0][3]['Amount'], 200)
        self.assertFalse(Membership.objects.exists())
        self.assertEqual(self._callback('ws_CO_1').json()['ResultCode'], 0)
        self._callback('ws_CO_1')  # duplicate callback is ignored
        self.assertEqual(Membership.objects.count(), 1)
        pay.refresh_from_db()
        self.assertEqual(pay.status, 'SUCCESS')
        self.assertEqual(self.client.get(reverse('resource_payment', args=[pay.pk]), {'format': 'json'}).json()['status'], 'SUCCESS')
        self.assertEqual(self.client.get(reverse('resource_download', args=[self.paid_file.pk])).status_code, 200)
        # recovery with phone + M-Pesa code
        self.client.logout()
        r = self.client.post(reverse('resource_recover'), {'phone': '0712 345 678', 'receipt': 'tkl3abc12x'})
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse('resource_recover'), {'password1': 'An0ther-pass-99', 'password2': 'An0ther-pass-99'})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(User.objects.get(username='janet@school.example').check_password('An0ther-pass-99'))

    def test_failed_or_short_payment_does_not_activate(self):
        u = User.objects.create_user('payer', password=PW)
        MembershipPayment.objects.create(user=u, plan=self.plan, phone='254700000000', amount=200, checkout_request_id='A')
        MembershipPayment.objects.create(user=u, plan=self.plan, phone='254700000000', amount=200, checkout_request_id='B')
        self._callback('A', code=1032)
        self._callback('B', amount=10, receipt='SHORT1')
        self.assertFalse(Membership.objects.exists())
        self.assertEqual(set(MembershipPayment.objects.values_list('status', flat=True)), {'FAILED'})

    def test_bad_token_rejected(self):
        r = self.client.post(reverse('resource_mpesa_callback', args=['wrong']), '{}', content_type='application/json')
        self.assertEqual(r.status_code, 404)


class PlatformAdminTests(LibraryBase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser('owner', 'o@example.com', PW)
        self.client.force_login(self.admin)

    def test_manage_pages_and_manual_grant(self):
        for name in ('resource_manage', 'resource_manage_new', 'resource_members'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for tab in ('payments', 'licences', 'plans', 'downloads', 'settings'):
            self.assertEqual(self.client.get(reverse('resource_members'), {'tab': tab}).status_code, 200, tab)
        reader = User.objects.create_user('walkin', password=PW)
        r = self.client.post(reverse('resource_members'), {'action': 'grant', 'g-username': 'walkin', 'g-plan': self.plan.pk, 'g-receipt': 'qwe123'})
        self.assertEqual(r.status_code, 302)
        m = Membership.objects.get(user=reader)
        self.assertEqual((m.source, m.mpesa_receipt), ('MANUAL', 'QWE123'))

    def test_admin_creates_platform_collection_with_link(self):
        r = self.client.post(reverse('resource_manage_new'), {'scope': 'platform', 'c-title': 'KJSEA 2025 Past Papers', 'c-rtype': 'PAST_PAPER', 'c-level': 'G9',
                                                              'c-year': '2025', 'c-term': '0', 'c-access': 'MEMBERS', 'c-published': 'on', 'f-kind': 'PAPER',
                                                              'f-link_title': 'Mathematics P1', 'f-link_url': 'https://example.com/m.pdf'})
        self.assertEqual(r.status_code, 302)
        c = Collection.objects.get(title='KJSEA 2025 Past Papers')
        self.assertIsNone(c.school)
        self.assertEqual(c.files.get().extension, 'LINK')

    def test_settings_saves_encrypted_secrets(self):
        self.client.post(reverse('resource_members'), {'action': 'settings', 's-library_name': 'esedu Repository', 's-tagline': 'x', 's-whatsapp': '0722546300',
                                                       's-environment': 'sandbox', 's-shortcode': '600000', 's-shortcode_type': 'PAYBILL', 's-passkey': 'secret-pass'})
        cfg = LibrarySettings.load()
        self.assertEqual(cfg.library_name, 'esedu Repository')
        self.assertNotIn('secret-pass', cfg.passkey_enc)
        self.assertEqual(cfg.get_secret('passkey'), 'secret-pass')
        self.assertEqual(cfg.whatsapp_link, 'https://wa.me/254722546300')
