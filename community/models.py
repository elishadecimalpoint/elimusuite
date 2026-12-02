"""Admissions pipeline, staff leave, internal messages, facilities and the school calendar."""
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel, ClassLevel, Stream, Student, StaffMember


class AdmissionApplication(TenantModel):
    STATUS = [('NEW', 'New'), ('REVIEW', 'Under review'), ('INTERVIEW', 'Interview / assessment'),
              ('OFFERED', 'Offer made'), ('ENROLLED', 'Enrolled'), ('REJECTED', 'Not successful'), ('WITHDRAWN', 'Withdrawn')]
    reference = models.CharField(max_length=20, blank=True, db_index=True)
    first_name = models.CharField(max_length=80)
    middle_name = models.CharField(max_length=80, blank=True)
    last_name = models.CharField(max_length=80)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=[('F', 'Female'), ('M', 'Male'), ('OTHER', 'Other')], blank=True)
    class_applied = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='applications')
    previous_school = models.CharField(max_length=160, blank=True)
    assessment_number = models.CharField('Assessment / UPI number', max_length=40, blank=True)
    special_needs = models.TextField('Medical or special needs (optional)', blank=True)
    guardian_name = models.CharField(max_length=160)
    guardian_relationship = models.CharField(max_length=40, blank=True)
    guardian_phone = models.CharField(max_length=30)
    guardian_email = models.EmailField(blank=True)
    birth_certificate = models.FileField(upload_to='admissions/', blank=True)
    report_form = models.FileField('Previous report / result slip', upload_to='admissions/', blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='NEW', db_index=True)
    interview_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    source = models.CharField(max_length=20, default='ONLINE', choices=[('ONLINE', 'Online form'), ('OFFICE', 'School office')])
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    enrolled_student = models.OneToOneField(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='admission_application')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.reference or self.pk}: {self.first_name} {self.last_name}'

    @property
    def full_name(self):
        return ' '.join(x for x in [self.first_name, self.middle_name, self.last_name] if x)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.reference:
            self.reference = f'APP-{timezone.localdate():%Y}-{self.pk:05d}'
            super().save(update_fields=['reference'])


class LeaveType(TenantModel):
    name = models.CharField(max_length=60)
    days_per_year = models.PositiveSmallIntegerField(default=0, help_text='0 = no annual limit')
    requires_document = models.BooleanField(default=False)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_leave_type_name')]

    def __str__(self):
        return self.name


def working_days(start, end):
    days, d = 0, start
    while d <= end:
        if d.weekday() < 5:
            days += 1
        d += timedelta(days=1)
    return days


class LeaveRequest(TenantModel):
    STATUS = [('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Declined'), ('CANCELLED', 'Cancelled')]
    staff = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name='leave_requests')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT)
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.PositiveSmallIntegerField(default=0)
    reason = models.TextField(blank=True)
    relief_staff = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True, related_name='relief_for')
    document = models.FileField(upload_to='leave/', blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING', db_index=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_comment = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-start_date']

    def clean(self):
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValidationError({'end_date': 'End date cannot be before the start date.'})
            self.days = working_days(self.start_date, self.end_date)
            if self.days == 0:
                raise ValidationError('The selected dates contain no working days.')
        if self.relief_staff_id and self.relief_staff_id == self.staff_id:
            raise ValidationError({'relief_staff': 'Relief staff must be someone else.'})
        if self.staff_id and self.start_date and self.end_date and self.status in ('PENDING', 'APPROVED'):
            clash = LeaveRequest.objects.filter(staff_id=self.staff_id, status__in=['PENDING', 'APPROVED'],
                                                start_date__lte=self.end_date, end_date__gte=self.start_date).exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError('You already have leave requested or approved for some of these dates.')

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)


class Conversation(TenantModel):
    subject = models.CharField(max_length=160)
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='school_conversations')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-last_message_at']

    def __str__(self):
        return self.subject


class Message(TenantModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    body = models.TextField()

    class Meta:
        ordering = ['created_at']


class ConversationRead(TenantModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='reads')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    last_read_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['conversation', 'user'], name='uq_conversation_read')]


class Facility(TenantModel):
    KIND = [('CLASSROOM', 'Classroom'), ('LAB', 'Laboratory'), ('HALL', 'Hall'), ('FIELD', 'Sports field'),
            ('DORM', 'Dormitory'), ('OFFICE', 'Office'), ('VEHICLE', 'Vehicle'), ('OTHER', 'Other')]
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=KIND, default='CLASSROOM')
    capacity = models.PositiveIntegerField(null=True, blank=True)
    location = models.CharField(max_length=120, blank=True)
    bookable = models.BooleanField(default=True)
    condition = models.CharField(max_length=12, default='GOOD', choices=[('GOOD', 'Good'), ('FAIR', 'Fair'), ('POOR', 'Needs repair'), ('CLOSED', 'Out of use')])
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'facilities'
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_facility_name')]

    def __str__(self):
        return self.name


class FacilityBooking(TenantModel):
    facility = models.ForeignKey(Facility, on_delete=models.CASCADE, related_name='bookings')
    title = models.CharField(max_length=160)
    start = models.DateTimeField()
    end = models.DateTimeField()
    booked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    status = models.CharField(max_length=10, default='CONFIRMED', choices=[('CONFIRMED', 'Confirmed'), ('CANCELLED', 'Cancelled')])
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['start']

    def clean(self):
        if self.start and self.end and self.end <= self.start:
            raise ValidationError({'end': 'End must be after start.'})
        if self.facility_id and not self.facility.bookable:
            raise ValidationError({'facility': 'This facility is not bookable.'})
        if self.facility_id and self.start and self.end and self.status == 'CONFIRMED':
            clash = FacilityBooking.objects.filter(facility_id=self.facility_id, status='CONFIRMED',
                                                   start__lt=self.end, end__gt=self.start).exclude(pk=self.pk).first()
            if clash:
                raise ValidationError(f'Already booked: "{clash.title}" {timezone.localtime(clash.start):%a %d %b %H:%M}–{timezone.localtime(clash.end):%H:%M}.')

    def save(self, *args, **kwargs):
        self.ensure_school()
        self.full_clean()
        return super().save(*args, **kwargs)


class FacilityIssue(TenantModel):
    facility = models.ForeignKey(Facility, on_delete=models.CASCADE, related_name='issues')
    description = models.TextField()
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    status = models.CharField(max_length=10, default='OPEN', choices=[('OPEN', 'Open'), ('FIXING', 'Being fixed'), ('RESOLVED', 'Resolved')])
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['status', '-created_at']


class SchoolEvent(TenantModel):
    KIND = [('ACADEMIC', 'Academic'), ('EXAM', 'Exams'), ('HOLIDAY', 'Holiday / closure'), ('MEETING', 'Meeting'),
            ('SPORTS', 'Sports & clubs'), ('PARENTS', 'Parents day'), ('OTHER', 'Other')]
    AUDIENCE = [('ALL', 'Everyone'), ('STAFF', 'Staff'), ('PARENTS', 'Parents'), ('STUDENTS', 'Learners')]
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=KIND, default='ACADEMIC')
    audience = models.CharField(max_length=10, choices=AUDIENCE, default='ALL')
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta:
        ordering = ['start_date', 'start_time']

    def clean(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date cannot be before the start date.'})

    @property
    def last_date(self):
        return self.end_date or self.start_date
