import re

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('head@gmail.com', 'head@gmail.com', 'Old-pass-12345')
        self.url = reverse('password_reset')

    def send(self):
        self.client.post(self.url, {'step': 'send', 'email': 'head@gmail.com', 'by': 'email'})

    def attempt(self, code):
        self.client.post(self.url, {'step': 'set', 'code': code, 'password': 'New-pass-67890!'})
        self.user.refresh_from_db()
        return self.user.check_password('New-pass-67890!')

    def code(self):
        return re.search(r'\d{6}', mail.outbox[-1].body).group()

    def test_right_code_changes_password(self):
        self.send()
        self.assertTrue(self.attempt(self.code()))

    def test_only_three_codes_are_sent_an_hour(self):
        for _ in range(6):
            self.client.cookies.clear()
            self.send()
        self.assertEqual(len(mail.outbox), 3)

    def test_wrong_guesses_are_limited_across_sessions(self):
        self.send()
        for _ in range(10):
            self.attempt('x')
        self.client.cookies.clear()
        self.send()
        self.assertFalse(self.attempt(self.code()))
