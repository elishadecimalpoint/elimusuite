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
        from django.core.cache import cache
        cache.clear()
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
