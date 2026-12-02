"""Automatic school timetables: bell schedule, rooms, lesson cards, teacher limits and placements."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from school.models import TenantModel, AcademicYear, Term, Stream, Subject, StaffMember

_N = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
_S = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
# Day index 0–6 = week A (or the only week), 7–13 = week B of a two-week (A/B) cycle.
DAY_NAMES = _N + [f'{d} (B)' for d in _N]
DAY_SHORT = _S + [f'{d} B' for d in _S]


def default_days():
    return [0, 1, 2, 3, 4]


class Timetable(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('PUBLISHED', 'Published')]
    name = models.CharField(max_length=120)
    academic_year = models.ForeignKey(AcademicYear, on_delete=models.SET_NULL, null=True, blank=True)
    term = models.ForeignKey(Term, on_delete=models.SET_NULL, null=True, blank=True)
    days = models.JSONField(default=default_days, help_text='Weekdays taught (0 = Monday).')
    status = models.CharField(max_length=10, choices=STATUS, default='DRAFT')
    generated_at = models.DateTimeField(null=True, blank=True)
    last_result = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    teacher_max_per_day = models.PositiveSmallIntegerField('Most lessons a teacher may have in a day', null=True, blank=True,
                                                           help_text='Applies to every teacher unless the teacher has their own limit.')
    teacher_min_per_day = models.PositiveSmallIntegerField('Fewest lessons on a day a teacher comes in', null=True, blank=True,
                                                           help_text='Avoids a teacher coming in for one lesson only.')
    class_max_per_day = models.PositiveSmallIntegerField('Most lessons a class may have in a day', null=True, blank=True)
    weeks = models.PositiveSmallIntegerField('Timetable cycle', choices=[(1, 'One week (same every week)'), (2, 'Two weeks (Week A / Week B)')], default=1)
    cycle_start = models.DateField('A Monday that is in Week A', null=True, blank=True,
                                   help_text='Two-week cycle only: weeks alternate A, B, A, B … from this date.')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name

    @property
    def cycle_days(self):
        base = sorted(d for d in self.days if d < 7)
        return base + [d + 7 for d in base] if self.weeks == 2 else base

    @property
    def day_list(self):
        if self.weeks == 2:
            return [(d, f'{_N[d % 7]} ({"A" if d < 7 else "B"})', f'{_S[d % 7]} {"A" if d < 7 else "B"}') for d in self.cycle_days]
        return [(d, DAY_NAMES[d], DAY_SHORT[d]) for d in self.cycle_days]

    def week_of(self, date):
        """'A' or 'B' for a date in a two-week cycle ('' for a one-week timetable)."""
        if self.weeks != 2:
            return ''
        from datetime import timedelta
        start = self.cycle_start or (self.term.start_date if self.term else date)
        start = start - timedelta(days=start.weekday())
        monday = date - timedelta(days=date.weekday())
        return 'A' if ((monday - start).days // 7) % 2 == 0 else 'B'

    def day_index(self, date):
        """The timetable day index for a calendar date (adds 7 in week B)."""
        return date.weekday() + (7 if self.week_of(date) == 'B' else 0)

    def day_label(self, d):
        return self.day_list_map().get(d, DAY_NAMES[d] if 0 <= d < 14 else str(d))

    def day_list_map(self):
        return {d: n for d, n, _ in self.day_list}


class TTPeriod(TenantModel):
    KIND = [('LESSON', 'Lesson'), ('BREAK', 'Break'), ('LUNCH', 'Lunch'), ('OTHER', 'Assembly / games / other')]
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='periods')
    order = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=30)
    start = models.TimeField()
    end = models.TimeField()
    kind = models.CharField(max_length=8, choices=KIND, default='LESSON')

    class Meta:
        ordering = ['order']

    def __str__(self):
        return f'{self.label} {self.start:%H:%M}–{self.end:%H:%M}'


class TTRoom(TenantModel):
    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=40, blank=True, help_text='e.g. Laboratory, Computer lab, Home science room')
    capacity = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_tt_room_name')]

    def __str__(self):
        return self.name


class LessonCard(TenantModel):
    """One subject taught by one teacher to one or more classes, N lessons a week (aSc "lesson")."""
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='cards')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    teacher = models.ForeignKey(StaffMember, on_delete=models.PROTECT, related_name='lesson_cards')
    streams = models.ManyToManyField(Stream, related_name='lesson_cards', help_text='Several classes = a joint lesson taught together.')
    per_week = models.PositiveSmallIntegerField('Lessons per week', default=5)
    doubles = models.PositiveSmallIntegerField('Double lessons per week', default=0, help_text='Each double uses two consecutive periods.')
    room = models.ForeignKey(TTRoom, on_delete=models.SET_NULL, null=True, blank=True, help_text='Needs this room (e.g. lab). Leave empty for the class room.')
    WEEK_PATTERN = [('BOTH', 'Every week'), ('A', 'Week A only'), ('B', 'Week B only')]
    week_pattern = models.CharField('Weeks (two-week cycle)', max_length=4, choices=WEEK_PATTERN, default='BOTH',
                                    help_text='For a two-week cycle. "Every week" repeats the lessons per week in both weeks.')

    class Meta:
        ordering = ['subject__name']

    def clean(self):
        if self.doubles * 2 > self.per_week:
            raise ValidationError({'doubles': 'Double lessons use two periods each; they cannot exceed the lessons per week.'})

    def __str__(self):
        return f'{self.subject} · {self.teacher.full_name}'


class TeacherLimit(TenantModel):
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='teacher_limits')
    teacher = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='+')
    unavailable = models.JSONField(default=list, blank=True, help_text='List of "day:period_order" slots the teacher cannot teach.')
    max_per_day = models.PositiveSmallIntegerField(null=True, blank=True)
    min_per_day = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['timetable', 'teacher'], name='uq_tt_teacher_limit')]


class SubjectRule(TenantModel):
    """Two subjects that must not follow each other (or not fall on the same day) for the same class."""
    RULES = [('NOT_CONSECUTIVE', 'must not follow each other'), ('NOT_SAME_DAY', 'must not be on the same day')]
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='subject_rules')
    subject_a = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='+')
    subject_b = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='+')
    rule = models.CharField(max_length=16, choices=RULES, default='NOT_CONSECUTIVE')
    break_separates = models.BooleanField('A break between them is allowed', default=True,
                                          help_text='If ticked, the two may sit either side of a break or lunch.')
    class_level = models.ForeignKey('school.ClassLevel', on_delete=models.CASCADE, null=True, blank=True, related_name='+',
                                    help_text='Leave empty for every class.')

    class Meta:
        ordering = ['subject_a__name', 'subject_b__name']

    def __str__(self):
        return f'{self.subject_a} and {self.subject_b} {self.get_rule_display()}'


class Placement(TenantModel):
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='placements')
    card = models.ForeignKey(LessonCard, on_delete=models.CASCADE, related_name='placements')
    day = models.PositiveSmallIntegerField()
    period = models.ForeignKey(TTPeriod, on_delete=models.CASCADE, related_name='placements')
    unit = models.PositiveSmallIntegerField(default=0, help_text='Which lesson of the card (a double shares one unit number).')
    locked = models.BooleanField(default=False)

    class Meta:
        ordering = ['day', 'period__order']


class Substitution(TenantModel):
    """Cover for an absent teacher's lesson on a given date."""
    timetable = models.ForeignKey(Timetable, on_delete=models.CASCADE, related_name='substitutions')
    date = models.DateField(db_index=True)
    absent_teacher = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='+')
    card = models.ForeignKey(LessonCard, on_delete=models.CASCADE, related_name='+')
    period = models.ForeignKey(TTPeriod, on_delete=models.CASCADE, related_name='+')
    cover = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True, related_name='covers')
    reason = models.CharField(max_length=120, blank=True)
    work_set = models.CharField('Work left for the class', max_length=255, blank=True)
    notified = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['date', 'period__order']
        constraints = [models.UniqueConstraint(fields=['date', 'card', 'period'], name='uq_tt_substitution')]
