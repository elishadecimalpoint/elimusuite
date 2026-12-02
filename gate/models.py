"""Gate attendance: learners scan their card (QR or barcode) when they arrive and leave. Arrival marks the class
register automatically, and parents can get an SMS on arrival, departure, or when their child has not arrived."""
from datetime import time

from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, SMSMessage


class GateSettings(TenantModel):
    sms_on_arrival = models.BooleanField('SMS the parent when the learner arrives', default=True)
    sms_on_departure = models.BooleanField('SMS the parent when the learner leaves', default=False)
    late_after = models.TimeField('Learners arriving after this time are marked late', default=time(7, 45))
    mark_register = models.BooleanField('Mark the class attendance register from gate scans', default=True)
    absence_alerts = models.BooleanField('Send absence alerts automatically every school day (9:00 am)', default=False)
    min_scans_for_alerts = models.PositiveSmallIntegerField(
        'Only send automatic absence alerts when at least this % of day scholars have scanned in', default=30,
        help_text='Protects against alerting every parent on a day the gate scanner was not used (e.g. a holiday).')
    arrival_template = models.CharField(max_length=300, default='{school}: {learner} ({adm}) arrived at school at {time}.')
    departure_template = models.CharField(max_length=300, default='{school}: {learner} ({adm}) left school at {time}.')
    absence_template = models.CharField(max_length=300, default='{school}: {learner} ({adm}) has not been recorded at school today, {date}. '
                                                                'If this is unexpected, please call the school.')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school'], name='uq_gate_settings_school')]

    @classmethod
    def for_school(cls, school_id):
        obj = cls.all_objects.filter(school_id=school_id).first()
        return obj or cls.objects.create(school_id=school_id)


class GateScan(TenantModel):
    DIRECTIONS = [('IN', 'Arrived'), ('OUT', 'Left')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='gate_scans')
    direction = models.CharField(max_length=3, choices=DIRECTIONS)
    scanned_at = models.DateTimeField(default=timezone.now, db_index=True)
    date = models.DateField(default=timezone.localdate, db_index=True)
    method = models.CharField(max_length=10, choices=[('SCAN', 'Card scan'), ('MANUAL', 'Typed'), ('OFFLINE', 'Synced from offline')], default='SCAN')
    late = models.BooleanField(default=False)
    scanned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    sms = models.ForeignKey(SMSMessage, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-scanned_at']
        indexes = [models.Index(fields=['school', 'date', 'student'])]

    def __str__(self):
        return f'{self.student} {self.direction} {self.scanned_at:%Y-%m-%d %H:%M}'


class AbsenceAlertRun(TenantModel):
    date = models.DateField()
    trigger = models.CharField(max_length=10, choices=[('MANUAL', 'Sent by staff'), ('AUTO', 'Automatic')], default='MANUAL')
    learners = models.PositiveIntegerField(default=0)
    sms_sent = models.PositiveIntegerField(default=0)
    run_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-date', '-created_at']
