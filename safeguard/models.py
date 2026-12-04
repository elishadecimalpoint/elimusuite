from django.conf import settings
from django.db import models

from school.models import TimeStamped, TenantModel, SchoolProfile

class TwoFactorPolicy(TimeStamped):
    """How often each kind of user must confirm an SMS code, per school.

    - always_roles (default Principal): a code at every sign-in; the mobile app asks again every `app_session_hours`.
    - frequent_roles (default Bursar): at most every `frequent_hours` hours on a device (84 h = twice a week).
    - everyone else, parents included: every `others_days` days (0 = never).
    - stepup_roles (default Principal): a fresh code for every financial transaction."""
    school = models.OneToOneField(SchoolProfile, on_delete=models.CASCADE, related_name='two_factor_policy')
    enabled = models.BooleanField('Require SMS codes', default=True)
    always_roles = models.JSONField(default=list, blank=True)
    frequent_roles = models.JSONField(default=list, blank=True)
    frequent_hours = models.PositiveSmallIntegerField('Hours between codes for the "regular" roles', default=84)
    others_days = models.PositiveSmallIntegerField('Days between codes for everyone else (0 = never)', default=30)
    stepup_roles = models.JSONField(default=list, blank=True)
    app_session_hours = models.PositiveSmallIntegerField('Mobile app: hours before "every sign-in" roles confirm again', default=12)

    @classmethod
    def for_school(cls, school):
        obj, _ = cls.objects.get_or_create(school=school, defaults={
            'always_roles': ['principal'], 'frequent_roles': ['bursar'], 'stepup_roles': ['principal']})
        return obj


class LoginCode(TimeStamped):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='login_codes')
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used = models.BooleanField(default=False)
    phone_hint = models.CharField(max_length=12, blank=True)

    class Meta:
        ordering = ['-created_at']


class BackupArchive(TenantModel):
    TRIGGERS = [('NIGHTLY', 'Nightly (automatic)'), ('MANUAL', 'Made by staff')]
    trigger = models.CharField(max_length=8, choices=TRIGGERS, default='MANUAL')
    data = models.BinaryField(editable=False)
    size = models.PositiveIntegerField(default=0)
    records = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class SignInPhone(TimeStamped):
    """Phone that receives sign-in codes for a login that has no linked staff record (e.g. an office account such as
    principal@school). Takes priority over the staff record's phone."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='sign_in_phone')
    phone = models.CharField(max_length=20)


class RateCounter(models.Model):
    """Shared counter for rate limits (failed sign-ins, SMS sends, recovery tries).

    Kept in the database so every server process sees the same numbers and limits survive restarts and deploys."""
    key = models.CharField(max_length=200, unique=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

    def __str__(self): return f'{self.key}={self.count}'
