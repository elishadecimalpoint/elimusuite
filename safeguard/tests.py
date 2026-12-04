import re
import io
import json
import os
import zipfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import reverse

from academics.tests import Base, PW
from school.models import StaffMember, SchoolMembership, SchoolRole, SMSMessage, SchoolProfile
from school.tenant import set_current_school_id, reset_current_school_id
from safeguard.models import BackupArchive, LoginCode, TwoFactorPolicy
from safeguard import backups, twofactor

AT = {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'}


def fake_sms(*, recipient, message, user=None):
    return SMSMessage.objects.create(recipient=recipient, message=message, status='SENT')


class TwoStepTests(Base):
    def make(self, username, role, phone='0712345678'):
        u = get_user_model().objects.create_user(username, password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=self.school, user=u)
        m.roles.add(SchoolRole.objects.get(school=self.school, code=role))
        if phone is not None:
            t = set_current_school_id(self.school.pk)
            try:
                StaffMember.objects.create(full_name=username, staff_number=username.upper(), role=role, phone=phone, user=u)
            finally:
                reset_current_school_id(t)
        return u

    def last_code(self):
        sms = SMSMessage.all_objects.filter(message__startswith='ElimuSuite code').latest('id')
        return re.search(r'(\d{6})', sms.message).group(1)

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_principal_needs_code_at_every_sign_in(self, _sms):
        self.make('princ', 'principal')
        r = self.client.post(reverse('login'), {'username': 'princ', 'password': PW})
        self.assertRedirects(r, reverse('login_verify'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        page = self.client.get(reverse('login_verify'))
        self.assertContains(page, '•••• 678')
        self.assertContains(page, 'every sign-in')
        bad = self.client.post(reverse('login_verify'), {'code': '000000' if self.last_code() != '000000' else '111111'})
        self.assertContains(bad, 'not correct')
        ok = self.client.post(reverse('login_verify'), {'code': self.last_code(), 'trust': '1'})
        self.assertEqual(ok.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)
        self.assertNotIn(twofactor.TRUST_COOKIE, ok.cookies)  # principals are never remembered
        self.client.logout()
        r = self.client.post(reverse('login'), {'username': 'princ', 'password': PW})
        self.assertEqual(r.url, reverse('login_verify'))

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_bursar_remembered_for_84_hours_teacher_for_30_days(self, _sms):
        import time as _t
        for name, role, hours in (('burs', 'bursar', 84), ('tchr', 'teacher', 30 * 24)):
            self.make(name, role)
            self.client.cookies.clear()
            r = self.client.post(reverse('login'), {'username': name, 'password': PW})
            self.assertEqual(r.url, reverse('login_verify'))
            ok = self.client.post(reverse('login_verify'), {'code': self.last_code(), 'trust': '1'})
            cookie = ok.cookies[twofactor.TRUST_COOKIE].value
            self.client.logout()
            self.client.cookies[twofactor.TRUST_COOKIE] = cookie
            r = self.client.post(reverse('login'), {'username': name, 'password': PW})
            self.assertNotEqual(r.url, reverse('login_verify'))   # remembered
            self.client.logout()
            with mock.patch('safeguard.twofactor.time.time', return_value=_t.time() + hours * 3600 + 60):
                self.client.cookies[twofactor.TRUST_COOKIE] = cookie
                r = self.client.post(reverse('login'), {'username': name, 'password': PW})
                self.assertEqual(r.url, reverse('login_verify'))   # asked again after the interval
            self.client.session.flush()

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_no_phone_skip_and_lockout_after_attempts(self, _sms):
        self.make('nophone', 'bursar', phone=None)
        r = self.client.post(reverse('login'), {'username': 'nophone', 'password': PW})
        self.assertNotEqual(r.url, reverse('login_verify'))
        self.client.logout()
        self.make('burs', 'bursar')
        self.client.post(reverse('login'), {'username': 'burs', 'password': PW})
        for _ in range(4):
            self.client.post(reverse('login_verify'), {'code': '999999' if self.last_code() != '999999' else '888888'})
        r = self.client.post(reverse('login_verify'), {'code': '999999' if self.last_code() != '999999' else '888888'})
        self.assertRedirects(r, reverse('login'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_parent_gets_monthly_code_on_guardian_phone(self, _sms):
        r = self.client.post(reverse('login'), {'username': 'parent', 'password': PW})
        self.assertEqual(r.url, reverse('login_verify'))
        self.assertEqual(SMSMessage.all_objects.latest('id').recipient, '0700000000')

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_principal_confirms_each_financial_transaction(self, _sms):
        from safeguard import stepup
        u = self.make('princ', 'principal')
        m = SchoolMembership.objects.get(user=u)
        m.roles.add(SchoolRole.objects.get(school=self.school, code='bursar'))  # e.g. a principal who also receipts fees
        self.client.force_login(u)
        url = reverse('payment_create')
        r = self.client.post(url, {'amount': '500', 'note': 'x'})
        self.assertRedirects(r, reverse('stepup_verify'), fetch_redirect_response=False)
        self.assertIn('confirm this payment', SMSMessage.all_objects.latest('id').message)
        page = self.client.get(reverse('stepup_verify'))
        self.assertContains(page, '•••• 678')
        ok = self.client.post(reverse('stepup_verify'), {'code': self.last_code()})
        self.assertContains(ok, f'action="{url}"')
        self.assertContains(ok, 'name="amount" value="500"')
        r = self.client.post(url, {'amount': '500', 'note': 'x'})     # the auto re-submit goes through
        self.assertNotEqual(getattr(r, 'url', ''), reverse('stepup_verify'))
        self.assertNotIn(stepup.GRANT, self.client.session)            # single use
        r = self.client.post(url, {'amount': '500', 'note': 'x'})
        self.assertEqual(r.url, reverse('stepup_verify'))

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_bursar_not_asked_per_transaction_by_default(self, _sms):
        self.client.force_login(self.make('burs', 'bursar'))
        r = self.client.post(reverse('payment_create'), {'amount': '500'})
        self.assertNotEqual(getattr(r, 'url', ''), reverse('stepup_verify'))

    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_without_sms_gateway_password_only(self, _sms):
        with mock.patch.dict(os.environ, {'AT_USERNAME': '', 'AT_API_KEY': ''}):
            self.make('admin2', 'school-admin')
            r = self.client.post(reverse('login'), {'username': 'admin2', 'password': PW})
            self.assertNotEqual(r.url, reverse('login_verify'))

    @mock.patch.dict(os.environ, AT)
    @mock.patch('school.portal_services.send_sms', side_effect=fake_sms)
    def test_policy_off_and_settings_page(self, _sms):
        pol = TwoFactorPolicy.for_school(self.school)
        pol.enabled = False
        pol.save()
        self.make('princ2', 'principal')
        r = self.client.post(reverse('login'), {'username': 'princ2', 'password': PW})
        self.assertNotEqual(r.url, reverse('login_verify'))
        self.client.logout()
        self.staff('adm', 'school-admin')
        page = self.client.get(reverse('security_settings'))
        self.assertContains(page, 'SMS gateway connected')
        self.client.post(reverse('security_settings'), {'enabled': 'on', 'always': ['principal', 'school-admin'], 'frequent': ['bursar'],
                                                         'frequent_hours': 48, 'others_days': 14, 'stepup': ['principal', 'bursar'], 'app_session_hours': 8})
        pol.refresh_from_db()
        self.assertTrue(pol.enabled)
        self.assertEqual(sorted(pol.always_roles), ['principal', 'school-admin'])
        self.assertEqual((pol.frequent_hours, pol.others_days, pol.app_session_hours), (48, 14, 8))
        self.assertEqual(sorted(pol.stepup_roles), ['bursar', 'principal'])

    def test_next_redirect_is_kept_safe(self):
        with mock.patch.dict(os.environ, AT), mock.patch('school.portal_services.send_sms', side_effect=fake_sms):
            self.make('p3', 'principal')
            self.client.post(reverse('login') + '?next=https://evil.example/x', {'username': 'p3', 'password': PW, 'next': 'https://evil.example/x'})
            r = self.client.post(reverse('login_verify'), {'code': self.last_code()})
            self.assertFalse(r.url.startswith('https://evil'))


@override_settings()
class BackupTests(Base):
    def test_backup_contains_only_this_school_and_lists(self):
        other = SchoolProfile.objects.create(name='Rival School', status='ACTIVE')
        t = set_current_school_id(other.pk)
        try:
            from school.models import ClassLevel, Student
            lvl = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
            Student.objects.create(admission_number='RIVAL1', first_name='Secret', last_name='Learner', class_level=lvl)
        finally:
            reset_current_school_id(t)
        self.staff('adm', 'school-admin')
        r = self.client.post(reverse('backup_list'), {'make': '1'}, follow=True)
        self.assertContains(r, 'Backup made')
        t = set_current_school_id(self.school.pk)
        try:
            arch = BackupArchive.objects.get()
        finally:
            reset_current_school_id(t)
        dl = self.client.get(reverse('backup_download', args=[arch.pk]))
        self.assertEqual(dl['Content-Type'], 'application/zip')
        z = zipfile.ZipFile(io.BytesIO(dl.content))
        names = z.namelist()
        self.assertIn('lists/learners.csv', names)
        self.assertIn('data/school.student.json', names)
        everything = b''.join(z.read(n) for n in names)
        self.assertIn(b'Baraka', everything)
        self.assertNotIn(b'RIVAL1', everything)
        self.assertNotIn(b'pbkdf2', everything)  # no password hashes
        self.assertGreater(json.loads(z.read('manifest.json'))['records'], 5)

    def test_keeps_latest_and_permissions(self):
        with mock.patch.dict(os.environ, {'BACKUP_KEEP': '2'}):
            for _ in range(3):
                backups.store(self.school)
        t = set_current_school_id(self.school.pk)
        try:
            self.assertEqual(BackupArchive.objects.count(), 2)
        finally:
            reset_current_school_id(t)
        self.staff('tch', 'teacher')
        self.assertEqual(self.client.get(reverse('backup_list')).status_code, 403)
        arch = BackupArchive.all_objects.first()
        self.assertEqual(self.client.get(reverse('backup_download', args=[arch.pk])).status_code, 403)

    def test_nightly_and_jobs_endpoint(self):
        res = backups.run_nightly()
        self.assertTrue(any('Hillside' in r for r in res))
        self.assertEqual(self.client.post(reverse('run_jobs')).status_code, 404)  # disabled without JOBS_TOKEN
        token = 'x' * 40
        with mock.patch.dict(os.environ, {'JOBS_TOKEN': token}):
            self.assertEqual(self.client.post(reverse('run_jobs'), HTTP_AUTHORIZATION='Bearer wrong').status_code, 404)
            with mock.patch('safeguard.views.threading.Thread') as th:
                r = self.client.post(reverse('run_jobs') + '?task=nightly', HTTP_AUTHORIZATION=f'Bearer {token}')
                self.assertEqual(r.status_code, 202)
                th.assert_called_once()
            from safeguard import views
            views._running.release()


class DailyJobsCommandTests(Base):
    def test_daily_jobs_runs_both_groups(self):
        from io import StringIO
        from django.core.management import call_command
        out = StringIO()
        call_command('daily_jobs', only='nightly', stdout=out)
        self.assertIn('Backups:', out.getvalue())
        out = StringIO()
        call_command('daily_jobs', only='morning', stdout=out)
        self.assertIn('Absence alerts:', out.getvalue())


class LoginThrottleTests(Base):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache
        cache.clear()

    def test_web_login_locks_after_repeated_wrong_passwords(self):
        get_user_model().objects.create_user('victim', password=PW)
        for _ in range(8):
            r = self.client.post(reverse('login'), {'username': 'victim', 'password': 'guess'})
            self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse('login'), {'username': 'victim', 'password': PW})  # even the right password is refused while locked
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, 'Too many wrong passwords', status_code=429)
        self.assertNotIn('_auth_user_id', self.client.session)
        from safeguard.models import RateCounter
        RateCounter.objects.all().delete()  # the 15-minute window has passed
        r = self.client.post(reverse('login'), {'username': 'victim', 'password': PW})
        self.assertEqual(r.status_code, 302)

    def test_success_resets_counter(self):
        get_user_model().objects.create_user('u2', password=PW)
        for _ in range(5):
            self.client.post(reverse('login'), {'username': 'u2', 'password': 'x'})
        self.assertEqual(self.client.post(reverse('login'), {'username': 'u2', 'password': PW}).status_code, 302)
        self.client.logout()
        for _ in range(5):
            self.client.post(reverse('login'), {'username': 'u2', 'password': 'x'})
        self.assertEqual(self.client.post(reverse('login'), {'username': 'u2', 'password': PW}).status_code, 302)



class SecurityHardeningTests(Base):
    """Regression tests for the December 2026 security review."""

    def test_changing_x_forwarded_for_does_not_dodge_the_lock(self):
        get_user_model().objects.create_user('target', password=PW)
        for i in range(8):
            self.client.post(reverse('login'), {'username': 'target', 'password': 'guess'}, HTTP_X_FORWARDED_FOR=f'10.0.0.{i}, 1.2.3.4')
        r = self.client.post(reverse('login'), {'username': 'target', 'password': PW}, HTTP_X_FORWARDED_FOR='99.9.9.9, 1.2.3.4')
        self.assertEqual(r.status_code, 429)

    def test_client_ip_uses_address_added_by_our_proxy(self):
        from django.test import RequestFactory
        from safeguard.throttle import client_ip
        req = RequestFactory().get('/', HTTP_X_FORWARDED_FOR='6.6.6.6, 41.90.1.2', REMOTE_ADDR='10.0.0.1')
        self.assertEqual(client_ip(req), '41.90.1.2')
        with mock.patch.dict(os.environ, {'TRUSTED_PROXY_HOPS': '0'}):
            self.assertEqual(client_ip(req), '10.0.0.1')

    @mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k', 'OWNER_SIGNIN_PHONE': '0711000111'})
    def test_platform_owner_needs_sms_code(self):
        get_user_model().objects.create_superuser('owner', 'o@example.com', PW)
        with mock.patch('school.portal_services.send_sms') as sms:
            r = self.client.post(reverse('login'), {'username': 'owner', 'password': PW})
        self.assertRedirects(r, reverse('login_verify'), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(sms.called)

    def test_admin_login_goes_through_main_sign_in_and_is_owner_only(self):
        r = self.client.get('/admin/login/?next=/admin/')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.url.startswith(reverse('login')))
        self.staff('bursar1', 'bursar')  # is_staff, but not the platform owner
        self.assertNotEqual(self.client.get('/admin/').status_code, 200)

    def test_learner_names_cannot_inject_script(self):
        token = set_current_school_id(self.school.pk)
        try:
            from school.models import Student
            evil = Student.objects.create(admission_number='<script>alert(1)</script>', first_name='Eve', last_name='X', class_level=self.level)
        finally:
            reset_current_school_id(token)
        self.staff('head1', 'school-admin')
        r = self.client.get(reverse('learner_welfare', args=[evil.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, '<script>alert(1)</script>')
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')

    def test_recovery_refuses_staff_accounts_and_limits_tries_on_server(self):
        from django.utils import timezone
        from datetime import timedelta
        from resources.models import Membership
        staff = self.staff('clerk1', 'bursar'); self.client.logout()
        Membership.objects.create(user=staff, starts_at=timezone.now(), expires_at=timezone.now() + timedelta(days=30), phone='254711222333', mpesa_receipt='TKL3ABC12X')
        r = self.client.post(reverse('resource_recover'), {'phone': '0711222333', 'receipt': 'TKL3ABC12X'}, follow=True)
        self.assertContains(r, 'cannot be recovered here')
        self.assertIsNone(self.client.session.get('resource_recover_uid'))
        for _ in range(6):
            self.client.cookies.clear()  # a fresh session must not reset the limit
            r = self.client.post(reverse('resource_recover'), {'phone': '0711999888', 'receipt': 'WRONG00000'}, follow=True)
        self.assertContains(r, 'Too many attempts')

    @mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'})
    def test_sms_codes_are_rate_limited(self):
        user = get_user_model().objects.create_user('sms1', password=PW)
        with mock.patch('school.portal_services.send_sms'):
            self.assertTrue(twofactor.send_code(user, '0711000222')[0])
            self.assertFalse(twofactor.send_code(user, '0711000222')[0])  # an unused code went out seconds ago
            LoginCode.objects.filter(user=user).update(used=True)
            sent = sum(twofactor.send_code(user, '0711000222')[0] or LoginCode.objects.filter(user=user).update(used=True) * 0 for _ in range(20))
        self.assertLess(sent, 20)
        self.assertLessEqual(LoginCode.objects.filter(user=user).count(), twofactor.SEND_LIMIT)

    def test_other_parents_cannot_open_learner_photos(self):
        token = set_current_school_id(self.school.pk)
        try:
            from school.models import Student
            Student.objects.filter(pk=self.other.pk).update(photo='student_photos/amina.jpg')
        finally:
            reset_current_school_id(token)
        self.client.force_login(self.parent_user)  # parent of Baraka, not Amina
        self.assertEqual(self.client.get('/media/student_photos/amina.jpg').status_code, 404)
        self.staff('head2', 'school-admin')
        with mock.patch('django.core.files.storage.default_storage.exists', return_value=True), \
             mock.patch('django.core.files.storage.default_storage.open', return_value=io.BytesIO(b'img')):
            self.assertEqual(self.client.get('/media/student_photos/amina.jpg').status_code, 200)
