from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, ClassLevel, Stream, Subject, StaffMember, Student, Term, Lesson
from academics.models import SubStrand


# ------------------------------------------------------------------ lesson attendance
class LessonRegister(TenantModel):
    """One class register for one timetable lesson on one date."""
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name='registers')
    date = models.DateField(db_index=True)
    taken_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    topic = models.CharField('Topic taught', max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'lesson', 'date'], name='uq_lesson_register')]
        ordering = ['-date']


class LessonAttendanceMark(TenantModel):
    STATUS = [('PRESENT', 'Present'), ('ABSENT', 'Absent'), ('LATE', 'Late'), ('EXCUSED', 'Excused')]
    register = models.ForeignKey(LessonRegister, on_delete=models.CASCADE, related_name='marks')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='lesson_marks')
    status = models.CharField(max_length=8, choices=STATUS, default='PRESENT')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['register', 'student'], name='uq_lesson_mark')]


# ------------------------------------------------------------------ syllabus coverage
class CoverageRecord(TenantModel):
    STATUS = [('IN_PROGRESS', 'In progress'), ('COVERED', 'Covered')]
    sub_strand = models.ForeignKey(SubStrand, on_delete=models.CASCADE, related_name='coverage')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='+')
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name='+')
    status = models.CharField(max_length=12, choices=STATUS, default='IN_PROGRESS')
    lessons_taught = models.PositiveSmallIntegerField(default=0)
    date_covered = models.DateField(null=True, blank=True)
    teacher = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    notes = models.CharField(max_length=240, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'sub_strand', 'class_level', 'term'], name='uq_coverage')]


# ------------------------------------------------------------------ comment bank
class BankComment(TenantModel):
    KIND = [('CLASS_TEACHER', "Class teacher's remark"), ('HEAD_TEACHER', "Head teacher's remark"), ('LEARNING_AREA', 'Learning-area comment')]
    BAND = [('ANY', 'Any performance'), ('EE', 'Exceeding expectations (EE)'), ('ME', 'Meeting expectations (ME)'), ('AE', 'Approaching expectations (AE)'), ('BE', 'Below expectations (BE)')]
    kind = models.CharField(max_length=14, choices=KIND, default='CLASS_TEACHER')
    band = models.CharField('Performance', max_length=3, choices=BAND, default='ANY')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='+', help_text='Only for learning-area comments; leave empty for any subject.')
    text = models.CharField(max_length=300, help_text='Use {name}, {he}, {his} and {him} so the comment fits any learner.')
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['kind', 'band', 'text']

    def fill(self, student):
        g = (student.gender or '').upper()
        he, his, him = ('she', 'her', 'her') if g == 'F' else ('he', 'his', 'him') if g == 'M' else ('they', 'their', 'them')
        out = self.text.replace('{name}', student.first_name).replace('{he}', he).replace('{his}', his).replace('{him}', him)
        return out[:1].upper() + out[1:] if out else out


# ------------------------------------------------------------------ badges
class Badge(TenantModel):
    CATEGORY = [('ACADEMIC', 'Academic'), ('CHARACTER', 'Character and values'), ('SPORT', 'Sports and clubs'), ('LEADERSHIP', 'Leadership'), ('ATTENDANCE', 'Attendance'), ('OTHER', 'Other')]
    name = models.CharField(max_length=80)
    emoji = models.CharField(max_length=8, default='🏅')
    category = models.CharField(max_length=10, choices=CATEGORY, default='CHARACTER')
    description = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['category', 'name']
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_badge_name')]

    def __str__(self):
        return f'{self.emoji} {self.name}'


class BadgeAward(TenantModel):
    badge = models.ForeignKey(Badge, on_delete=models.CASCADE, related_name='awards')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='badge_awards')
    awarded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    date = models.DateField(default=timezone.localdate)
    reason = models.CharField(max_length=240, blank=True)

    class Meta:
        ordering = ['-date', '-pk']


# ------------------------------------------------------------------ packaged lessons
class PackagedLesson(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('PUBLISHED', 'Published to learners')]
    title = models.CharField(max_length=160)
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name='+')
    class_level = models.ForeignKey(ClassLevel, on_delete=models.PROTECT, related_name='+')
    sub_strand = models.ForeignKey(SubStrand, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    summary = models.TextField(blank=True)
    objectives = models.TextField(blank=True, help_text='What the learner will be able to do. One per line.')
    status = models.CharField(max_length=10, choices=STATUS, default='DRAFT')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return self.title


class PackagedLessonItem(TenantModel):
    KIND = [('NOTES', 'Notes to read'), ('ACTIVITY', 'Activity to do'), ('VIDEO', 'Video link'), ('LINK', 'Web link / resource'), ('REVIEW', 'Check-your-understanding question')]
    lesson = models.ForeignKey(PackagedLesson, on_delete=models.CASCADE, related_name='items')
    kind = models.CharField(max_length=8, choices=KIND, default='NOTES')
    title = models.CharField(max_length=160)
    body = models.TextField(blank=True)
    url = models.URLField(blank=True, help_text='For video and link items (https only).')
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ['order', 'pk']


class LessonProgress(TenantModel):
    lesson = models.ForeignKey(PackagedLesson, on_delete=models.CASCADE, related_name='progress')
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='lesson_progress')
    completed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['lesson', 'student'], name='uq_lesson_progress')]


# ------------------------------------------------------------------ learning tools and AI tutor
class ToolSetting(TenantModel):
    key = models.CharField(max_length=30)
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'key'], name='uq_tool_setting')]


class TutorChat(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='tutor_chats')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    title = models.CharField(max_length=120, blank=True)
    flagged = models.BooleanField(default=False, help_text='A message suggested the learner may need support from a trusted adult.')
    reviewed = models.BooleanField(default=False)

    class Meta:
        ordering = ['-updated_at']


class TutorMessage(TenantModel):
    chat = models.ForeignKey(TutorChat, on_delete=models.CASCADE, related_name='messages')
    from_learner = models.BooleanField(default=True)
    text = models.TextField()

    class Meta:
        ordering = ['created_at', 'pk']
