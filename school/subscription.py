"""Free trial for self-registered schools: active for TRIAL_DAYS, then pending (awaiting payment) until the platform owner approves."""
import os
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

TRIAL_DAYS = int(os.environ.get('SCHOOL_TRIAL_DAYS', '30') or 30)


def _price_text():
    from .pricing import price_text
    return price_text()


def platform_payment_details():
    return {
        'paybill': os.environ.get('PLATFORM_PAYBILL', '').strip(),
        'account_hint': os.environ.get('PLATFORM_ACCOUNT_HINT', 'your school code').strip(),
        'bank': os.environ.get('PLATFORM_BANK_DETAILS', '').strip(),
        'price': os.environ.get('PLATFORM_SUBSCRIPTION_PRICE', '').strip() or _price_text(),
        'contact': os.environ.get('PLATFORM_CONTACT', '').strip(),
    }


def start_trial(school):
    school.status = 'ACTIVE'
    school.trial_ends_on = timezone.localdate() + timedelta(days=TRIAL_DAYS)
    school.pending_reason = ''


def expire_trials(force=False):
    """Move unpaid schools whose trial has ended to PENDING. Runs at most once an hour per process (or via cron command)."""
    from .models import SchoolProfile
    today = timezone.localdate()
    key = f'elimu-trials-expired-{today}-{timezone.now().hour}'
    if not force and cache.get(key):
        return 0
    n = SchoolProfile.objects.filter(status='ACTIVE', payment_status='UNVERIFIED', trial_ends_on__isnull=False,
                                     trial_ends_on__lt=today).update(status='PENDING', pending_reason='TRIAL_ENDED', updated_at=timezone.now())
    cache.set(key, 1, 3600)
    return n
