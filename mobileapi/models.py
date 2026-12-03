"""Sign-in tokens for the ElimuSuite Android app, and replay protection for offline submissions."""
from django.conf import settings
from django.db import models


class ApiToken(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='api_tokens')
    key_hash = models.CharField(max_length=64, unique=True)
    prefix = models.CharField(max_length=12)
    device = models.CharField(max_length=120, blank=True)
    school_id = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True, help_text='Last SMS-code confirmation on this device')
    expires_at = models.DateTimeField()
    revoked = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user} · {self.device or "device"} · {self.prefix}…'


class ApiReplay(models.Model):
    """The answer already given for a client_id, so a retried offline submission is not applied twice."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    school_id = models.IntegerField()
    client_id = models.CharField(max_length=64)
    response = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'school_id', 'client_id'], name='uq_api_replay')]
