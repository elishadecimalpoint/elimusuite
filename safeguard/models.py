from django.conf import settings
from django.db import models

from school.models import TimeStamped, TenantModel, SchoolProfile

DEFAULT_2FA_ROLES = ['school-admin', 'principal', 'bursar']


class TwoFactorPolicy(TimeStamped):
    """Which roles in a school must confirm a code sent by SMS when they sign in."""
    school = models.OneToOneField(SchoolProfile, on_delete=models.CASCADE, related_name='two_factor_policy')
    enabled = models.BooleanField('Require a one-time SMS code at sign-in', default=True)
    role_codes = models.JSONField(default=list, blank=True)
    trust_days = models.PositiveSmallIntegerField('Days a trusted device skips the code', default=30)

    @classmethod
    def for_school(cls, school):
        obj, _ = cls.objects.get_or_create(school=school, defaults={'role_codes': list(DEFAULT_2FA_ROLES)})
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
