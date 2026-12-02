from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from school.models import SchoolProfile

User = get_user_model()
PW = 'V3ry-strong-pass!'


class TrialTests(TestCase):
    def register(self):
        return self.client.post(reverse('school_register'), {'school_name': 'Kapsabet Hills', 'categories': ['JUNIOR'], 'school_code': 'KH01',
                                                             'username': 'khadmin', 'admin_name': 'KH Admin', 'admin_email': 'a@kh.example',
                                                             'password1': PW, 'password2': PW})

    def test_trial_then_pending_then_paid_and_approved(self):
        r = self.register()
        self.assertContains(r, 'FREE TRIAL')
        s = SchoolProfile.objects.get(name='Kapsabet Hills')
        self.assertEqual(s.status, 'ACTIVE')
        self.assertEqual((s.trial_ends_on - timezone.localdate()).days, 30)
        self.client.login(username='khadmin', password=PW)
        r = self.client.get(reverse('dashboard'))
        self.assertContains(r, 'Free trial')
        # trial ends
        SchoolProfile.objects.filter(pk=s.pk).update(trial_ends_on=timezone.localdate() - timedelta(days=1))
        cache.clear()
        r = self.client.get(reverse('dashboard'))
        self.assertRedirects(r, '/schools/pending/', fetch_redirect_response=False)
        s.refresh_from_db()
        self.assertEqual((s.status, s.pending_reason), ('PENDING', 'TRIAL_ENDED'))
        self.assertContains(self.client.get('/schools/pending/'), 'awaiting payment')
        self.client.post('/schools/pending/', {'payment_reference': 'qkx12abcd'})
        s.refresh_from_db()
        self.assertEqual(s.payment_reference, 'QKX12ABCD')
        # super admin: cannot approve before verifying, then verifies and approves
        owner = User.objects.create_superuser('owner', 'o@x.example', PW)
        self.client.force_login(owner)
        self.assertContains(self.client.get(reverse('platform_school_list')), 'Ref sent')
        self.client.post(reverse('platform_school_action', args=[s.pk, 'approve']))
        s.refresh_from_db()
        self.assertEqual(s.status, 'PENDING')
        self.client.post(reverse('platform_school_action', args=[s.pk, 'verify-payment']), {'payment_reference': 'QKX12ABCD'})
        self.client.post(reverse('platform_school_action', args=[s.pk, 'approve']))
        s.refresh_from_db()
        self.assertEqual((s.status, s.payment_status), ('ACTIVE', 'VERIFIED'))
        cache.clear()
        self.client.login(username='khadmin', password=PW)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 200)

    def test_owner_can_extend_trial(self):
        self.register()
        s = SchoolProfile.objects.get(name='Kapsabet Hills')
        SchoolProfile.objects.filter(pk=s.pk).update(status='PENDING', pending_reason='TRIAL_ENDED', trial_ends_on=timezone.localdate() - timedelta(days=2))
        self.client.force_login(User.objects.create_superuser('owner2', 'o2@x.example', PW))
        self.client.post(reverse('platform_school_action', args=[s.pk, 'extend-trial']), {'days': 10})
        s.refresh_from_db()
        self.assertEqual(s.status, 'ACTIVE')
        self.assertEqual((s.trial_ends_on - timezone.localdate()).days, 10)
