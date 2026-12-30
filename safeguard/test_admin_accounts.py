import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from school.access_control import ensure_default_roles
from school.models import SchoolMembership, SchoolProfile, SchoolRole, SMSMessage
from safeguard import twofactor
from safeguard.models import SignInPhone

User = get_user_model()
PW = 'SafeTestPassword!2026'


class PrincipalTwoAccountsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = SchoolProfile.objects.create(name='Sot Demo School', status='ACTIVE')
        ensure_default_roles(cls.school)

    def member(self, username, *codes, extra=None):
        u = User.objects.create_user(username, password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=self.school, user=u, is_active=True, extra_permissions=extra or [])
        m.roles.set(SchoolRole.objects.filter(school=self.school, code__in=codes))
        return u, m

    def create(self, username, phone='', codes=('principal', 'school-admin')):
        roles = list(SchoolRole.objects.filter(school=self.school, code__in=codes).values_list('pk', flat=True))
        return self.client.post(reverse('school_user_access'), {
            'form_action': 'create_user', 'username': username, 'first_name': 'Jane', 'last_name': 'Principal',
            'password1': 'An0ther!Strong#Pass', 'password2': 'An0ther!Strong#Pass', 'user_type': 'academic',
            'roles': roles, 'is_active': 'on', 'sign_in_phone': phone})

    def test_principal_admin_creates_office_account_with_own_sms_phone(self):
        personal, _ = self.member('jane@gmail.com', 'principal', 'school-admin')
        self.client.force_login(personal)
        r = self.create('principal@sotdemo.ac.ke', phone='0722 111 222')
        self.assertEqual(r.status_code, 302, r.content[:2000])
        office = User.objects.get(username='principal@sotdemo.ac.ke')
        m = SchoolMembership.objects.get(school=self.school, user=office)
        self.assertEqual({r.code for r in m.roles.all()}, {'principal', 'school-admin'})
        self.assertEqual(SignInPhone.objects.get(user=office).phone, '0722 111 222')
        self.assertEqual(twofactor.staff_phone(office), '0722 111 222')
        # the office account is now protected by the SMS code at sign-in
        self.client.logout()
        with mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'}), \
                mock.patch('school.portal_services.send_sms', side_effect=lambda **kw: SMSMessage.all_objects.create(recipient=kw['recipient'], message=kw['message'], status='SENT')):
            r = self.client.post(reverse('login'), {'username': 'principal@sotdemo.ac.ke', 'password': 'An0ther!Strong#Pass'})
        self.assertRedirects(r, reverse('login_verify'), fetch_redirect_response=False)

    def test_bad_phone_rejected_and_phone_can_be_changed_or_cleared(self):
        personal, _ = self.member('jane2@gmail.com', 'principal', 'school-admin')
        self.client.force_login(personal)
        r = self.create('office2@sotdemo.ac.ke', phone='0722')
        self.assertContains(r, 'Enter a full phone number')
        self.create('office3@sotdemo.ac.ke', phone='0711000111')
        m = SchoolMembership.objects.get(school=self.school, user__username='office3@sotdemo.ac.ke')
        roles = list(m.roles.values_list('pk', flat=True))
        self.client.post(reverse('school_user_edit', args=[m.pk]), {'roles': roles, 'is_active': 'on', 'sign_in_phone': ''})
        self.assertFalse(SignInPhone.objects.filter(user=m.user).exists())

    def test_only_a_school_administrator_can_give_the_administrator_role(self):
        manager, _ = self.member('helper', 'teacher', extra=['users.manage'])
        self.client.force_login(manager)
        roles = self.client.get(reverse('school_user_access')).context['create_form'].fields['roles'].queryset
        self.assertFalse(roles.filter(code='school-admin').exists())
        admin, _ = self.member('realadmin', 'principal', 'school-admin')
        self.client.force_login(admin)
        page = self.client.get(reverse('school_user_access'))
        page = self.client.post(reverse('school_user_access'), {'form_action': 'create_user', 'user_type': 'academic'})
        self.assertTrue(page.context['create_form'].fields['roles'].queryset.filter(code='school-admin').exists())

    def test_last_administrator_cannot_be_removed_or_disabled(self):
        admin, m = self.member('onlyadmin', 'principal', 'school-admin')
        self.client.force_login(admin)
        principal_only = list(SchoolRole.objects.filter(school=self.school, code='principal').values_list('pk', flat=True))
        r = self.client.post(reverse('school_user_edit', args=[m.pk]), {'roles': principal_only, 'is_active': 'on'})
        self.assertContains(r, 'last active School Administrator')
        both = list(m.roles.values_list('pk', flat=True))
        r = self.client.post(reverse('school_user_edit', args=[m.pk]), {'roles': both})  # trying to disable the account
        self.assertContains(r, 'last active School Administrator')
        self.assertTrue(SchoolMembership.objects.get(pk=m.pk).is_active)
        # with a second administrator in place the change is allowed
        self.member('secondadmin', 'school-admin')
        r = self.client.post(reverse('school_user_edit', args=[m.pk]), {'roles': principal_only, 'is_active': 'on'})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(SchoolMembership.objects.get(pk=m.pk).roles.filter(code='school-admin').exists())
