"""Extra school modules: full learner profile (UPI, documents, comments), leaving and clearance, optional subjects, staff attendance,
visitor log, school website, automations and e-learning (live classes and learning materials). Everything is per school."""
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import AcademicYear, ClassLevel, StaffMember, Stream, Student, Subject, TenantModel

User = settings.AUTH_USER_MODEL


class LearnerExtra(TenantModel):
    RESIDENCE = [('DAY', 'Day scholar'), ('BOARDING', 'Boarder'), ('DAY_BOARDING', 'Day boarder')]
    student = models.OneToOneField(Student, on_delete=models.CASCADE, related_name='extra')
    upi_number = models.CharField('NEMIS / UPI number', max_length=30, blank=True)
    birth_certificate_no = models.CharField('Birth certificate number', max_length=40, blank=True)
    nationality = models.CharField(max_length=60, default='Kenyan', blank=True)
    religion = models.CharField(max_length=60, blank=True)
    blood_group = models.CharField(max_length=5, blank=True, choices=[(g, g) for g in ('A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-')])
    residence = models.CharField('Learner category', max_length=14, choices=RESIDENCE, default='DAY')
    house = models.CharField(max_length=60, blank=True)
    previous_school = models.CharField(max_length=160, blank=True)
    special_needs = models.CharField('Special needs / allergies (notes)', max_length=250, blank=True)

    def __str__(self):
        return f'Details of {self.student}'


def _doc_path(instance, filename):
    return f'learner_docs/{timezone.now():%Y}/{secrets.token_hex(6)}_{filename[-80:]}'


class LearnerDocument(TenantModel):
    CATEGORY = [('BIRTH', 'Birth certificate'), ('TRANSFER', 'Transfer / leaving letter'), ('MEDICAL', 'Medical'), ('RESULTS', 'Previous results'),
                ('CONSENT', 'Consent / agreement'), ('ID', 'Parent / guardian ID'), ('OTHER', 'Other')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='documents')
    category = models.CharField(max_length=10, choices=CATEGORY, default='OTHER')
    title = models.CharField(max_length=120)
    file = models.FileField(upload_to=_doc_path)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']


class LearnerComment(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='+')
    body = models.TextField(max_length=2000)

    class Meta:
        ordering = ['-created_at']


class Mention(TenantModel):
    """A staff member tagged with @username in a comment."""
    comment = models.ForeignKey(LearnerComment, on_delete=models.CASCADE, related_name='mentions')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learner_mentions')
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']


class LeavingRecord(TenantModel):
    REASON = [('TRANSFER', 'Transferred to another school'), ('COMPLETED', 'Completed the school'), ('WITHDRAWN', 'Withdrawn by parent'),
              ('EXPELLED', 'Expelled / discontinued'), ('OTHER', 'Other')]
    STATUS = [('DRAFT', 'In progress'), ('ISSUED', 'Certificate issued')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='leaving_records')
    reason = models.CharField(max_length=10, choices=REASON, default='TRANSFER')
    leaving_date = models.DateField(default=timezone.localdate)
    destination = models.CharField('Going to (school / place)', max_length=160, blank=True)
    conduct = models.CharField(max_length=120, blank=True, default='Good')
    remarks = models.CharField(max_length=250, blank=True)
    library_cleared = models.BooleanField('Library books returned', default=False)
    fees_cleared = models.BooleanField('Fees cleared or waived', default=False)
    property_returned = models.BooleanField('Textbooks, uniform and other school property returned', default=False)
    boarding_cleared = models.BooleanField('Boarding items and keys cleared', default=True)
    status = models.CharField(max_length=8, choices=STATUS, default='DRAFT')
    certificate_number = models.CharField(max_length=30, blank=True)
    issued_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    issued_on = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def cleared(self):
        return self.library_cleared and self.fees_cleared and self.property_returned and self.boarding_cleared


class OptionalEnrolment(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='optional_subjects')
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='optional_enrolments')
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.CASCADE, related_name='+')

    class Meta:
        unique_together = [('school', 'student', 'subject', 'academic_year')]
        ordering = ['student__last_name', 'student__first_name']


class StaffAttendance(TenantModel):
    STATUS = [('PRESENT', 'Present'), ('LATE', 'Late'), ('ABSENT', 'Absent'), ('LEAVE', 'On leave'), ('OFFICIAL', 'Official duty')]
    staff = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='attendance_records')
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=8, choices=STATUS, default='PRESENT')
    time_in = models.TimeField(null=True, blank=True)
    time_out = models.TimeField(null=True, blank=True)
    note = models.CharField(max_length=160, blank=True)
    marked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        unique_together = [('school', 'staff', 'date')]
        ordering = ['-date', 'staff__full_name']


class Visitor(TenantModel):
    name = models.CharField(max_length=120)
    id_number = models.CharField('ID / passport number', max_length=30, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    organisation = models.CharField(max_length=120, blank=True)
    purpose = models.CharField(max_length=160)
    person_visited = models.CharField(max_length=120, blank=True)
    vehicle = models.CharField('Vehicle registration', max_length=20, blank=True)
    badge_number = models.CharField(max_length=10, blank=True)
    time_in = models.DateTimeField(default=timezone.now)
    time_out = models.DateTimeField(null=True, blank=True)
    signed_in_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-time_in']


class SchoolSite(TenantModel):
    """The school's public web page, shown at /site/<school code>/."""
    published = models.BooleanField('Show the website to the public', default=False)
    headline = models.CharField(max_length=160, blank=True)
    about = models.TextField(blank=True)
    mission = models.TextField('Mission and vision', blank=True)
    programmes = models.TextField('Classes and programmes offered', blank=True)
    facilities = models.TextField('Facilities and activities', blank=True)
    contact_note = models.CharField('Extra contact details (visiting hours, location notes)', max_length=250, blank=True)
    hero_image = models.ImageField(upload_to='school_logos/site/', blank=True)
    show_apply_button = models.BooleanField('Show the "Apply for admission" button', default=True)
    show_news = models.BooleanField('Show news', default=True)

    class Meta:
        unique_together = [('school',)]


class SitePost(TenantModel):
    title = models.CharField(max_length=160)
    body = models.TextField()
    date = models.DateField(default=timezone.localdate)
    published = models.BooleanField(default=True)

    class Meta:
        ordering = ['-date', '-id']


class AutomationRule(TenantModel):
    TRIGGER = [('ABSENT_DAYS', 'A learner has been absent for N school days in a row'), ('FEE_BALANCE', 'A learner\'s fee balance is above N shillings'),
               ('BIRTHDAY', 'A learner\'s birthday is today')]
    name = models.CharField(max_length=100)
    trigger = models.CharField(max_length=12, choices=TRIGGER)
    threshold = models.PositiveIntegerField('N', default=3, help_text='Days absent, or shillings of fee balance. Ignored for birthdays.')
    message = models.CharField(max_length=300, help_text='Tags you can use: {learner} {class} {balance} {days} {school}')
    repeat_after_days = models.PositiveSmallIntegerField('Do not repeat for the same learner within (days)', default=7)
    active = models.BooleanField(default=True)
    last_run = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['name']


class AutomationLog(TenantModel):
    rule = models.ForeignKey(AutomationRule, on_delete=models.CASCADE, related_name='logs')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='+')
    phone = models.CharField(max_length=30, blank=True)
    message = models.CharField(max_length=400)
    ok = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']


class LiveClass(TenantModel):
    PROVIDER = [('JITSI', 'Jitsi Meet (free, created for you)'), ('ZOOM', 'Zoom'), ('MEET', 'Google Meet'), ('TEAMS', 'Microsoft Teams'), ('OTHER', 'Other link')]
    title = models.CharField(max_length=140)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='live_classes')
    stream = models.ForeignKey(Stream, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    teacher = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    starts_at = models.DateTimeField()
    duration_minutes = models.PositiveSmallIntegerField(default=40)
    provider = models.CharField(max_length=6, choices=PROVIDER, default='JITSI')
    join_url = models.URLField(blank=True, help_text='Paste the meeting link for Zoom, Meet, Teams or another service. Not needed for Jitsi.')
    notes = models.CharField('Notes for learners', max_length=250, blank=True)
    room = models.CharField(max_length=60, blank=True, editable=False)

    class Meta:
        ordering = ['starts_at']

    def save(self, *a, **kw):
        if self.provider == 'JITSI':
            if not self.room:
                self.room = f'ElimuSuite-{secrets.token_urlsafe(9).replace("_", "x").replace("-", "y")}'
            self.join_url = f'https://meet.jit.si/{self.room}'
        super().save(*a, **kw)

    @property
    def ends_at(self):
        return self.starts_at + timezone.timedelta(minutes=self.duration_minutes)

    @property
    def is_live(self):
        now = timezone.now()
        return self.starts_at - timezone.timedelta(minutes=10) <= now <= self.ends_at


def _material_path(instance, filename):
    return f'learning_materials/{timezone.now():%Y}/{secrets.token_hex(6)}_{filename[-80:]}'


class LearningMaterial(TenantModel):
    KIND = [('VIDEO', 'Video (link)'), ('DOCUMENT', 'Document / notes (file)'), ('LINK', 'Website link'), ('NOTES', 'Typed notes')]
    title = models.CharField(max_length=140)
    kind = models.CharField(max_length=8, choices=KIND, default='DOCUMENT')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='learning_materials')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    url = models.URLField(blank=True)
    file = models.FileField(upload_to=_material_path, blank=True)
    notes = models.TextField(blank=True)
    posted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    published = models.BooleanField(default=True)

    class Meta:
        ordering = ['-created_at']


def _homework_path(instance, filename):
    return f'homework/{timezone.now():%Y}/{secrets.token_hex(6)}_{filename[-80:]}'


class Homework(TenantModel):
    title = models.CharField(max_length=140)
    instructions = models.TextField(blank=True)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='homework')
    stream = models.ForeignKey(Stream, on_delete=models.SET_NULL, null=True, blank=True, related_name='+', help_text='Leave empty for every stream of the class.')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    teacher = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    assigned_on = models.DateField(default=timezone.localdate)
    due_at = models.DateTimeField('Due')
    max_score = models.PositiveSmallIntegerField('Marked out of', default=10)
    allow_text = models.BooleanField('Learners may type an answer', default=True)
    allow_file = models.BooleanField('Learners may upload a file or photo', default=True)
    attachment = models.FileField('Worksheet (optional file for learners)', upload_to=_homework_path, blank=True)
    published = models.BooleanField(default=True)

    class Meta:
        ordering = ['-due_at']

    def learners(self):
        qs = Student.objects.filter(class_level=self.class_level, status='ACTIVE')
        return qs.filter(stream=self.stream) if self.stream_id else qs


class HomeworkSubmission(TenantModel):
    homework = models.ForeignKey(Homework, on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='homework_submissions')
    text = models.TextField(blank=True)
    file = models.FileField(upload_to=_homework_path, blank=True)
    submitted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    submitted_at = models.DateTimeField(default=timezone.now)
    late = models.BooleanField(default=False)
    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    feedback = models.CharField(max_length=500, blank=True)
    marked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    marked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [('school', 'homework', 'student')]
        ordering = ['student__last_name', 'student__first_name']

    @property
    def marked(self):
        return self.marked_at is not None


class ExamTarget(TenantModel):
    """A target mean score (percent) for a subject in a class and term. A target with no stream applies to every stream without its own target."""
    term = models.ForeignKey('school.Term', on_delete=models.CASCADE, related_name='+')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='+')
    stream = models.ForeignKey(Stream, on_delete=models.CASCADE, null=True, blank=True, related_name='+')
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='+')
    target_percent = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        ordering = ['class_level__name', 'subject__name']
