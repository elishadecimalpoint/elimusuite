"""Teaching & learning models: CBC report cards, online exams, curriculum,
lesson plans and class work. All records are school-scoped via TenantModel."""
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import (
    TenantModel, Student, Term, ClassLevel, Stream, Subject, StaffMember, Examination,
)

# KNEC 8-level performance scale (junior / senior school CBC reporting).
RUBRIC = [
    ('EE1', 'Exceptional', 8, 85), ('EE2', 'Very good', 7, 73),
    ('ME1', 'Good', 6, 61), ('ME2', 'Fair', 5, 50),
    ('AE1', 'Needs improvement', 4, 37), ('AE2', 'Below average', 3, 25),
    ('BE1', 'Well below average', 2, 13), ('BE2', 'Minimal', 1, 0),
]
RUBRIC_CHOICES = [(code, f'{code} – {label}') for code, label, _p, _m in RUBRIC]
RUBRIC_LABELS = {code: label for code, label, _p, _m in RUBRIC}
RUBRIC_POINTS = {code: points for code, _l, points, _m in RUBRIC}

CORE_COMPETENCIES = [
    ('COMMUNICATION', 'Communication and collaboration'),
    ('CRITICAL_THINKING', 'Critical thinking and problem solving'),
    ('CREATIVITY', 'Creativity and imagination'),
    ('CITIZENSHIP', 'Citizenship'),
    ('DIGITAL_LITERACY', 'Digital literacy'),
    ('LEARNING_TO_LEARN', 'Learning to learn'),
    ('SELF_EFFICACY', 'Self-efficacy'),
]
CORE_VALUES = [
    ('LOVE', 'Love'), ('RESPONSIBILITY', 'Responsibility'), ('RESPECT', 'Respect'),
    ('UNITY', 'Unity'), ('PEACE', 'Peace'), ('PATRIOTISM', 'Patriotism'), ('INTEGRITY', 'Integrity'),
]


def level_for_percentage(pct):
    """Map a 0–100 percentage to the 8-level rubric code."""
    if pct is None:
        return None
    pct = Decimal(str(pct))
    for code, _label, _points, minimum in RUBRIC:
        if pct >= minimum:
            return code
    return 'BE2'


def _verification_code():
    return secrets.token_hex(5).upper()


class ClassTeacher(TenantModel):
    """The class teacher responsible for a stream (signs report cards)."""
    stream = models.ForeignKey(Stream, on_delete=models.CASCADE, related_name='class_teachers')
    teacher = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name='class_teacher_of')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'stream'], name='uq_class_teacher_stream')]

    def __str__(self):
        return f'{self.stream}: {self.teacher.full_name}'


class ReportCard(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('REVIEW', 'Ready for review'), ('PUBLISHED', 'Published')]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='report_cards')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, related_name='report_cards')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT)
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS, default='DRAFT', db_index=True)
    class_teacher_remark = models.TextField(blank=True)
    head_teacher_remark = models.TextField(blank=True)
    verification_code = models.CharField(max_length=16, unique=True, default=_verification_code, editable=False)
    # Frozen copy of the learning areas, attendance and ratings taken at publication,
    # so a published card never changes if marks are edited later.
    snapshot = models.JSONField(default=dict, blank=True)
    review_requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    review_requested_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['class_level__name', 'stream__name', 'student__last_name', 'student__first_name']
        constraints = [models.UniqueConstraint(fields=['school', 'student', 'term'], name='uq_report_card_student_term')]

    def __str__(self):
        return f'Report card {self.student} – {self.term}'

    @property
    def reference(self):
        return f'RC-{self.pk}'

    @property
    def is_locked(self):
        return self.status == 'PUBLISHED'

    def ratings_for(self, kind):
        return {r.item: r.level for r in self.ratings.all() if r.kind == kind}


class ReportRating(TenantModel):
    KIND = [('COMPETENCY', 'Core competency'), ('VALUE', 'Value')]
    report = models.ForeignKey(ReportCard, on_delete=models.CASCADE, related_name='ratings')
    kind = models.CharField(max_length=12, choices=KIND)
    item = models.CharField(max_length=40)
    level = models.CharField(max_length=4, choices=RUBRIC_CHOICES)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['report', 'kind', 'item'], name='uq_report_rating_item')]

    def clean(self):
        valid = dict(CORE_COMPETENCIES if self.kind == 'COMPETENCY' else CORE_VALUES)
        if self.item not in valid:
            raise ValidationError({'item': 'Unknown competency or value.'})


class LearningAreaComment(TenantModel):
    report = models.ForeignKey(ReportCard, on_delete=models.CASCADE, related_name='area_comments')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    comment = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['report', 'subject'], name='uq_report_area_subject')]


# ------------------------------------------------------------------ Online exams
class OnlineExam(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('OPEN', 'Open to learners'), ('CLOSED', 'Closed')]
    title = models.CharField(max_length=160)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='online_exams')
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True)
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, verbose_name='Learning area')
    term = models.ForeignKey(Term, on_delete=models.PROTECT, null=True, blank=True)
    learning_outcome = models.CharField(max_length=255, blank=True)
    instructions = models.TextField(blank=True)
    time_allowed = models.PositiveSmallIntegerField(default=40, validators=[MinValueValidator(1)], help_text='Minutes')
    is_practice = models.BooleanField(default=False, help_text='Learners can sit it again and again and see their score.')
    shuffle_questions = models.BooleanField(default=False)
    show_answers_after = models.BooleanField(default=True, help_text='Show correct answers once submitted.')
    status = models.CharField(max_length=10, choices=STATUS, default='DRAFT', db_index=True)
    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    linked_examination = models.ForeignKey(
        Examination, on_delete=models.SET_NULL, null=True, blank=True, related_name='online_exams',
        help_text='Optional: copy final scores into this assessment as marks.')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def total_marks(self):
        return self.questions.aggregate(t=models.Sum('marks'))['t'] or Decimal('0')

    def is_available(self, now=None):
        now = now or timezone.now()
        if self.status != 'OPEN':
            return False
        if self.opens_at and now < self.opens_at:
            return False
        if self.closes_at and now > self.closes_at:
            return False
        return True

    def eligible_students(self):
        qs = Student.objects.filter(class_level=self.class_level, status='ACTIVE')
        if self.stream_id:
            qs = qs.filter(stream=self.stream)
        return qs


class Question(TenantModel):
    KIND = [
        ('SINGLE', 'Multiple choice (one answer)'), ('MULTI', 'Multiple choice (several answers)'),
        ('TRUE_FALSE', 'True / False'), ('SHORT', 'Short answer'), ('NUMBER', 'Numeric answer'),
        ('ESSAY', 'Essay / open answer (teacher marks)'),
    ]
    exam = models.ForeignKey(OnlineExam, on_delete=models.CASCADE, related_name='questions')
    order = models.PositiveSmallIntegerField(default=1)
    kind = models.CharField(max_length=12, choices=KIND, default='SINGLE')
    text = models.TextField()
    options = models.JSONField(default=list, blank=True)
    # SINGLE/TRUE_FALSE: [index]; MULTI: [indices]; SHORT: [accepted strings]; NUMBER: [value, tolerance]
    correct = models.JSONField(default=list, blank=True)
    marks = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('1'), validators=[MinValueValidator(Decimal('0'))])
    explanation = models.TextField(blank=True)

    class Meta:
        ordering = ['order', 'pk']

    def __str__(self):
        return f'Q{self.order}: {self.text[:50]}'

    @property
    def self_marking(self):
        return self.kind != 'ESSAY' and bool(self.correct)

    def clean(self):
        if self.kind in ('SINGLE', 'MULTI') and len([o for o in self.options if str(o).strip()]) < 2:
            raise ValidationError({'options': 'Give at least two answer options.'})
        if self.kind == 'TRUE_FALSE':
            self.options = ['True', 'False']
        n = len(self.options)
        if self.kind in ('SINGLE', 'TRUE_FALSE', 'MULTI') and self.correct:
            if any((not isinstance(i, int)) or i < 0 or i >= n for i in self.correct):
                raise ValidationError({'correct': 'Correct answer must point to one of the options.'})
            if self.kind != 'MULTI' and len(self.correct) != 1:
                raise ValidationError({'correct': 'Choose exactly one correct option.'})
        if self.kind == 'NUMBER' and self.correct:
            try:
                [float(x) for x in self.correct[:2]]
            except (TypeError, ValueError):
                raise ValidationError({'correct': 'Numeric answers need a number (and optional tolerance).'})

    def mark(self, response):
        """Return awarded marks for a learner response, or None if it needs a teacher."""
        if not self.self_marking:
            return None
        full, zero = self.marks, Decimal('0')
        try:
            if self.kind in ('SINGLE', 'TRUE_FALSE'):
                return full if response is not None and int(response) == int(self.correct[0]) else zero
            if self.kind == 'MULTI':
                chosen = sorted(int(x) for x in (response or []))
                return full if chosen == sorted(int(x) for x in self.correct) else zero
            if self.kind == 'SHORT':
                given = ' '.join(str(response or '').lower().split())
                accepted = {' '.join(str(a).lower().split()) for a in self.correct}
                return full if given and given in accepted else zero
            if self.kind == 'NUMBER':
                target = float(self.correct[0])
                tolerance = float(self.correct[1]) if len(self.correct) > 1 else 0.0
                return full if response not in (None, '') and abs(float(response) - target) <= tolerance else zero
        except (TypeError, ValueError):
            return zero
        return None


class ExamAttempt(TenantModel):
    STATUS = [('IN_PROGRESS', 'In progress'), ('SUBMITTED', 'Awaiting teacher marking'), ('MARKED', 'Marked')]
    exam = models.ForeignKey(OnlineExam, on_delete=models.CASCADE, related_name='attempts')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='exam_attempts')
    started_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    auto_submitted = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=STATUS, default='IN_PROGRESS', db_index=True)
    score = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    max_score = models.DecimalField(max_digits=7, decimal_places=2, default=Decimal('0'))
    question_order = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'{self.student} – {self.exam}'

    @property
    def deadline(self):
        return self.started_at + timezone.timedelta(minutes=self.exam.time_allowed)

    @property
    def seconds_left(self):
        return max(0, int((self.deadline - timezone.now()).total_seconds()))

    @property
    def percentage(self):
        if self.score is None or not self.max_score:
            return None
        return (self.score / self.max_score * 100).quantize(Decimal('0.1'))

    def recalculate(self, save=True):
        answers = list(self.answers.select_related('question'))
        self.max_score = sum((a.question.marks for a in answers), Decimal('0')) or self.exam.total_marks
        pending = any(a.awarded is None for a in answers)
        self.score = sum((a.awarded or Decimal('0') for a in answers), Decimal('0'))
        if self.status != 'IN_PROGRESS':
            self.status = 'SUBMITTED' if pending else 'MARKED'
        if save:
            self.save(update_fields=['score', 'max_score', 'status', 'updated_at'])
        return self.score


class ExamAnswer(TenantModel):
    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='answers')
    response = models.JSONField(null=True, blank=True)
    awarded = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    feedback = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['attempt', 'question'], name='uq_exam_answer_question')]


# ------------------------------------------------------------------ Curriculum
class Strand(TenantModel):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='strands')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='strands')
    name = models.CharField(max_length=160)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['subject__name', 'class_level__name', 'order', 'name']

    def __str__(self):
        return f'{self.subject} {self.class_level}: {self.name}'


class SubStrand(TenantModel):
    strand = models.ForeignKey(Strand, on_delete=models.CASCADE, related_name='sub_strands')
    name = models.CharField(max_length=160)
    suggested_lessons = models.PositiveSmallIntegerField(default=1)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return f'{self.strand.name} › {self.name}'


class LearningOutcome(TenantModel):
    sub_strand = models.ForeignKey(SubStrand, on_delete=models.CASCADE, related_name='outcomes')
    code = models.CharField(max_length=20, blank=True)
    description = models.TextField()

    class Meta:
        ordering = ['code', 'pk']

    def __str__(self):
        return f'{self.code} {self.description[:60]}'.strip()


class LessonPlan(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('SUBMITTED', 'Submitted'), ('APPROVED', 'Approved'), ('RETURNED', 'Returned for changes')]
    teacher = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name='lesson_plans')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT)
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True)
    lesson_date = models.DateField(default=timezone.localdate)
    duration_minutes = models.PositiveSmallIntegerField(default=40)
    sub_strand = models.ForeignKey(SubStrand, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    learning_outcomes = models.TextField(help_text='By the end of the lesson the learner should be able to…')
    key_inquiry_question = models.CharField(max_length=255, blank=True)
    resources = models.TextField(blank=True)
    introduction = models.TextField(blank=True)
    development = models.TextField(blank=True, help_text='Lesson steps / learner activities')
    conclusion = models.TextField(blank=True)
    assessment = models.TextField(blank=True)
    reflection = models.TextField(blank=True, help_text='Completed after teaching')
    status = models.CharField(max_length=12, choices=STATUS, default='DRAFT', db_index=True)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    reviewer_comment = models.TextField(blank=True)

    class Meta:
        ordering = ['-lesson_date', '-pk']

    def __str__(self):
        return f'{self.lesson_date} {self.subject} – {self.title}'


class ClassWork(TenantModel):
    KIND = [('HOMEWORK', 'Homework'), ('CLASSWORK', 'Class work'), ('PROJECT', 'Project'), ('NOTES', 'Notes / resource')]
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=12, choices=KIND, default='HOMEWORK')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT)
    stream = models.ForeignKey(Stream, on_delete=models.PROTECT, null=True, blank=True)
    instructions = models.TextField()
    attachment = models.FileField(upload_to='classwork/', blank=True)
    due_date = models.DateField(null=True, blank=True)
    max_marks = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    accepts_submissions = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    def eligible_students(self):
        qs = Student.objects.filter(class_level=self.class_level, status='ACTIVE')
        return qs.filter(stream=self.stream) if self.stream_id else qs


class ClassWorkSubmission(TenantModel):
    work = models.ForeignKey(ClassWork, on_delete=models.CASCADE, related_name='submissions')
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='classwork_submissions')
    text = models.TextField(blank=True)
    attachment = models.FileField(upload_to='classwork_submissions/', blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    score = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    feedback = models.TextField(blank=True)
    marked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['work', 'student'], name='uq_classwork_submission')]

    @property
    def is_late(self):
        return bool(self.work.due_date and self.submitted_at.date() > self.work.due_date)


class AIDraftLog(TenantModel):
    """Record of AI-drafted content for accountability (who asked, what was produced)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    purpose = models.CharField(max_length=40)
    prompt = models.TextField()
    response = models.TextField(blank=True)
    provider = models.CharField(max_length=40, blank=True)
    success = models.BooleanField(default=False)
