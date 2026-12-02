"""Learner welfare: discipline cases, health profiles and sick-bay visits (confidential), clubs and societies."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, StaffMember


class DisciplineCase(TenantModel):
    CATEGORY = [('LATENESS', 'Lateness'), ('ABSENT', 'Absent without leave'), ('UNIFORM', 'Uniform / grooming'), ('DISRESPECT', 'Disrespect / rudeness'),
                ('BULLYING', 'Bullying'), ('FIGHTING', 'Fighting'), ('CHEATING', 'Exam cheating'), ('PROPERTY', 'Damage / theft of property'),
                ('SUBSTANCE', 'Drugs / alcohol / smoking'), ('PHONE', 'Phone / gadget'), ('OUT_OF_BOUNDS', 'Out of bounds'), ('OTHER', 'Other')]
    SEVERITY = [('MINOR', 'Minor'), ('MODERATE', 'Moderate'), ('MAJOR', 'Major')]
    ACTION = [('', 'Not yet decided'), ('WARNING', 'Verbal / written warning'), ('COUNSELLING', 'Referred to counselling'), ('PUNISHMENT', 'Manual work / punishment'),
              ('PARENT', 'Parent called in'), ('DETENTION', 'Detention'), ('SUSPENSION', 'Suspension'), ('BOM', 'Referred to BOM'), ('OTHER', 'Other')]
    STATUS = [('OPEN', 'Open'), ('CLOSED', 'Closed')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='discipline_cases')
    date = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=14, choices=CATEGORY)
    severity = models.CharField(max_length=9, choices=SEVERITY, default='MINOR')
    description = models.TextField()
    action = models.CharField('Action taken', max_length=12, choices=ACTION, blank=True)
    action_notes = models.CharField(max_length=255, blank=True)
    follow_up = models.DateField('Follow-up date', null=True, blank=True)
    status = models.CharField(max_length=6, choices=STATUS, default='OPEN', db_index=True)
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    parent_notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-date', '-pk']


class HealthProfile(TenantModel):
    BLOOD = [('', 'Unknown'), ('A+', 'A+'), ('A-', 'A−'), ('B+', 'B+'), ('B-', 'B−'), ('AB+', 'AB+'), ('AB-', 'AB−'), ('O+', 'O+'), ('O-', 'O−')]
    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name='health_profile')
    blood_group = models.CharField(max_length=3, choices=BLOOD, blank=True)
    allergies = models.CharField(max_length=255, blank=True)
    conditions = models.CharField('Chronic conditions', max_length=255, blank=True)
    medication = models.CharField('Regular medication', max_length=255, blank=True)
    insurance = models.CharField('SHA / insurance number', max_length=60, blank=True)
    doctor = models.CharField('Family doctor / clinic', max_length=120, blank=True)
    doctor_phone = models.CharField(max_length=30, blank=True)
    emergency_contact = models.CharField(max_length=120, blank=True)
    emergency_phone = models.CharField(max_length=30, blank=True)
    notes = models.TextField(blank=True)

    @property
    def flagged(self):
        return bool(self.allergies or self.conditions or self.medication)


class SickBayVisit(TenantModel):
    OUTCOME = [('CLASS', 'Returned to class'), ('REST', 'Rest in sick bay'), ('HOME', 'Sent home'), ('REFERRED', 'Referred to clinic'), ('HOSPITAL', 'Taken to hospital')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='sickbay_visits')
    visited_at = models.DateTimeField(default=timezone.now)
    complaint = models.CharField(max_length=200)
    temperature = models.DecimalField('Temperature (°C)', max_digits=4, decimal_places=1, null=True, blank=True)
    treatment = models.CharField('Treatment / medicine given', max_length=255, blank=True)
    outcome = models.CharField(max_length=9, choices=OUTCOME, default='CLASS')
    attended_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    parent_notified = models.BooleanField(default=False)

    class Meta:
        ordering = ['-visited_at']


class Club(TenantModel):
    KIND = [('CLUB', 'Club'), ('SOCIETY', 'Society'), ('SPORT', 'Sport / games'), ('MOVEMENT', 'Uniformed movement'), ('OTHER', 'Other')]
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=9, choices=KIND, default='CLUB')
    patron = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True, related_name='clubs', verbose_name='Main patron')
    assistant_patrons = models.ManyToManyField(StaffMember, blank=True, related_name='assisted_clubs', verbose_name='Other patrons',
                                               help_text='Optional: more teachers who share the club.')
    meeting = models.CharField('Meets', max_length=80, blank=True, help_text='e.g. Wednesdays 4:00 pm, Lab 2')
    description = models.CharField(max_length=255, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def patron_names(self):
        names = [self.patron.full_name] if self.patron else []
        return names + [p.full_name for p in self.assistant_patrons.all() if p.pk != self.patron_id]


class ClubMember(TenantModel):
    ROLE = [('MEMBER', 'Member'), ('CHAIR', 'Chairperson'), ('VICE', 'Vice chair'), ('SECRETARY', 'Secretary'), ('TREASURER', 'Treasurer'), ('CAPTAIN', 'Captain')]
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name='members')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='club_memberships')
    role = models.CharField(max_length=9, choices=ROLE, default='MEMBER')
    joined = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ['club__name', 'student__last_name']
        constraints = [models.UniqueConstraint(fields=['club', 'student'], name='uniq_club_member')]


class ClubActivity(TenantModel):
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name='activities')
    date = models.DateField(default=timezone.localdate)
    title = models.CharField(max_length=140)
    notes = models.TextField(blank=True)
    attendance = models.PositiveIntegerField(null=True, blank=True)
    attendees = models.ManyToManyField(Student, blank=True, related_name='club_activities_attended')

    class Meta:
        ordering = ['-date']
