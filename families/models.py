from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, ClassLevel, StaffMember, Student, Guardian


# ------------------------------------------------------------------ parent-teacher meetings
class MeetingSession(TenantModel):
    STATUS = [('OPEN', 'Open for booking'), ('CLOSED', 'Closed')]
    title = models.CharField(max_length=140, help_text='E.g. Term 2 parents\' day, Grade 7 progress meetings.')
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_minutes = models.PositiveSmallIntegerField(default=10)
    venue = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=STATUS, default='OPEN')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-date', '-pk']

    def __str__(self):
        return f'{self.title} ({self.date:%d %b %Y})'


class MeetingSlot(TenantModel):
    STATUS = [('FREE', 'Free'), ('BOOKED', 'Booked'), ('DONE', 'Held'), ('NOSHOW', 'Did not attend')]
    session = models.ForeignKey(MeetingSession, on_delete=models.CASCADE, related_name='slots')
    teacher = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='meeting_slots')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=7, choices=STATUS, default='FREE')
    guardian = models.ForeignKey(Guardian, on_delete=models.SET_NULL, null=True, blank=True, related_name='meeting_slots')
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='meeting_slots')
    parent_note = models.CharField('What would you like to discuss?', max_length=240, blank=True)
    teacher_notes = models.TextField(blank=True)

    class Meta:
        ordering = ['starts_at', 'teacher__full_name']
        constraints = [models.UniqueConstraint(fields=['session', 'teacher', 'starts_at'], name='uq_meeting_slot')]

    def __str__(self):
        return f'{self.teacher.full_name} {timezone.localtime(self.starts_at):%H:%M}'


# ------------------------------------------------------------------ surveys
class Survey(TenantModel):
    AUDIENCE = [('PARENTS', 'Parents / guardians'), ('STUDENTS', 'Learners'), ('STAFF', 'Staff')]
    STATUS = [('DRAFT', 'Draft'), ('OPEN', 'Open'), ('CLOSED', 'Closed')]
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    audience = models.CharField(max_length=10, choices=AUDIENCE, default='PARENTS')
    anonymous = models.BooleanField(default=False, help_text='Answers are stored without the name of the person who gave them.')
    closes_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=7, choices=STATUS, default='DRAFT')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def is_open(self):
        return self.status == 'OPEN' and (not self.closes_on or self.closes_on >= timezone.localdate())


class SurveyQuestion(TenantModel):
    KIND = [('TEXT', 'Written answer'), ('CHOICE', 'Pick one'), ('MULTI', 'Pick several'), ('RATING', 'Rating 1–5'), ('YESNO', 'Yes / No')]
    survey = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name='questions')
    text = models.CharField(max_length=300)
    kind = models.CharField(max_length=6, choices=KIND, default='RATING')
    choices = models.TextField(blank=True, help_text='One choice per line (for “Pick one” and “Pick several”).')
    required = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['order', 'pk']

    def choice_list(self):
        return [c.strip() for c in self.choices.splitlines() if c.strip()]


class SurveyResponse(TenantModel):
    survey = models.ForeignKey(Survey, on_delete=models.CASCADE, related_name='responses')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    responder_key = models.CharField(max_length=64, db_index=True, help_text='Stops a second answer from the same person without storing who it was on anonymous surveys.')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['survey', 'responder_key'], name='uq_survey_responder')]


class SurveyAnswer(TenantModel):
    response = models.ForeignKey(SurveyResponse, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(SurveyQuestion, on_delete=models.CASCADE, related_name='answers')
    value = models.TextField(blank=True)


# ------------------------------------------------------------------ consent forms
class ConsentForm(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('OPEN', 'Open'), ('CLOSED', 'Closed')]
    title = models.CharField(max_length=160, help_text='E.g. Grade 6 trip to Nairobi National Museum.')
    body = models.TextField(help_text='What the parent is agreeing to: where, when, cost, what to bring, risks.')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.SET_NULL, null=True, blank=True, related_name='+', help_text='Leave empty to ask every parent.')
    event_date = models.DateField(null=True, blank=True)
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=7, choices=STATUS, default='DRAFT')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def learners(self):
        qs = Student.objects.filter(status='ACTIVE')
        return qs.filter(class_level=self.class_level) if self.class_level_id else qs


class ConsentResponse(TenantModel):
    DECISION = [('YES', 'Consent given'), ('NO', 'Consent declined')]
    form = models.ForeignKey(ConsentForm, on_delete=models.CASCADE, related_name='responses')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='consent_responses')
    guardian = models.ForeignKey(Guardian, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    decision = models.CharField(max_length=3, choices=DECISION)
    signed_name = models.CharField(max_length=160, help_text='Typing your full name counts as your signature.')
    note = models.CharField(max_length=240, blank=True)
    responded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['form', 'student'], name='uq_consent_form_student')]
