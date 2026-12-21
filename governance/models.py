from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, StaffMember, Student


class AppraisalCycle(TenantModel):
    STATUS = [('OPEN', 'Open'), ('CLOSED', 'Closed')]
    name = models.CharField(max_length=120, help_text='E.g. Term 2 2028 appraisal.')
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=6, choices=STATUS, default='OPEN')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        return self.name


class AppraisalCriterion(TenantModel):
    cycle = models.ForeignKey(AppraisalCycle, on_delete=models.CASCADE, related_name='criteria')
    name = models.CharField(max_length=140)
    description = models.CharField(max_length=240, blank=True)
    weight = models.PositiveSmallIntegerField(default=1)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['order', 'pk']


class Appraisal(TenantModel):
    STATUS = [('SELF', 'Waiting for self-assessment'), ('REVIEW', 'Waiting for appraiser'), ('REVIEWED', 'Reviewed, waiting for staff to acknowledge'), ('DONE', 'Completed')]
    cycle = models.ForeignKey(AppraisalCycle, on_delete=models.CASCADE, related_name='appraisals')
    staff = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='appraisals')
    appraiser = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    status = models.CharField(max_length=9, choices=STATUS, default='SELF')
    self_comments = models.TextField(blank=True)
    strengths = models.TextField(blank=True)
    development_needs = models.TextField(blank=True)
    targets = models.TextField('Targets for next period', blank=True)
    appraiser_comments = models.TextField(blank=True)
    staff_comments = models.TextField('Staff response', blank=True)
    overall_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    band = models.CharField(max_length=30, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['staff__full_name']
        constraints = [models.UniqueConstraint(fields=['cycle', 'staff'], name='uq_appraisal_cycle_staff')]


class AppraisalScore(TenantModel):
    appraisal = models.ForeignKey(Appraisal, on_delete=models.CASCADE, related_name='scores')
    criterion = models.ForeignKey(AppraisalCriterion, on_delete=models.CASCADE, related_name='scores')
    self_rating = models.PositiveSmallIntegerField(null=True, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    self_comment = models.CharField(max_length=300, blank=True)
    comment = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['appraisal', 'criterion'], name='uq_appraisal_score')]


class DataRequest(TenantModel):
    KIND = [('ACCESS', 'Access: a copy of their data'), ('CORRECTION', 'Correction of wrong data'), ('DELETION', 'Deletion / erasure'), ('OBJECTION', 'Objection to processing'),
            ('PORTABILITY', 'Transfer of their data (portability)')]
    STATUS = [('RECEIVED', 'Received'), ('PROGRESS', 'In progress'), ('DONE', 'Completed'), ('REFUSED', 'Declined (with reason)')]
    kind = models.CharField(max_length=12, choices=KIND, default='ACCESS')
    requester_name = models.CharField(max_length=160)
    requester_contact = models.CharField('Phone or email', max_length=120, blank=True)
    relationship = models.CharField('Relationship to the learner / staff', max_length=80, blank=True, help_text='E.g. parent, the learner (adult), staff member.')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='data_requests', help_text='The learner the data is about, if any.')
    details = models.TextField(blank=True)
    received_on = models.DateField(default=timezone.localdate)
    due_on = models.DateField(help_text='Date by which the school intends to respond. Confirm the current legal time limit with the ODPC / the Data Protection Act.')
    identity_verified = models.BooleanField(default=False, help_text='Tick once you have checked the requester is who they say they are, or the learner\'s parent or guardian.')
    status = models.CharField(max_length=8, choices=STATUS, default='RECEIVED')
    outcome = models.TextField('Outcome / reason', blank=True)
    completed_on = models.DateField(null=True, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['status', 'due_on']
