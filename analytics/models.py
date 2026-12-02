"""Exam analytics configuration: grading schemes, ranking rules, subject teachers and targets."""
from decimal import Decimal

from django.core.validators import MinValueValidator, MaxValueValidator
from django.conf import settings
from django.db import models

from school.models import TenantModel, ClassLevel, Subject, Stream, StaffMember

KCSE_BANDS = [('A', 80, 12, 'Excellent'), ('A-', 75, 11, 'Very good'), ('B+', 70, 10, 'Good'), ('B', 65, 9, 'Good'), ('B-', 60, 8, 'Fairly good'),
              ('C+', 55, 7, 'Average'), ('C', 50, 6, 'Average'), ('C-', 45, 5, 'Below average'), ('D+', 40, 4, 'Weak'), ('D', 35, 3, 'Weak'),
              ('D-', 30, 2, 'Poor'), ('E', 0, 1, 'Very poor')]
# CBC / CBE 8-level scale (EE1 85–100 … BE2 0–12). X = absent and Y = irregularity score 0 points and are never counted.
CBE_BANDS = [('EE1', 85, 8, 'Exceeding expectations'), ('EE2', 73, 7, 'Exceeding expectations'), ('ME1', 61, 6, 'Meeting expectations'),
             ('ME2', 50, 5, 'Meeting expectations'), ('AE1', 37, 4, 'Approaching expectations'), ('AE2', 25, 3, 'Approaching expectations'),
             ('BE1', 13, 2, 'Below expectations'), ('BE2', 0, 1, 'Below expectations')]
SPECIAL_GRADES = [('X', 'Absent'), ('Y', 'Irregularity')]
PRESETS = {'CBE': ('CBC', CBE_BANDS), 'KCSE': ('KCSE 12-point (A – E)', KCSE_BANDS)}


class GradingScheme(TenantModel):
    name = models.CharField(max_length=80)
    preset = models.CharField(max_length=8, blank=True, help_text='KCSE or CBE when created from a preset.')
    class_levels = models.ManyToManyField(ClassLevel, blank=True, related_name='grading_schemes',
                                          help_text='Classes that use this scheme. A class with none uses the default for its level type.')
    subjects = models.ManyToManyField(Subject, blank=True, related_name='grading_schemes',
                                      help_text='Optional: only these subjects (e.g. a stricter Mathematics scale). Leave empty for all subjects.')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def max_points(self):
        return max((b.points for b in self.bands.all()), default=Decimal('12'))

    @classmethod
    def from_preset(cls, school, key):
        name, bands = PRESETS[key]
        scheme = cls.all_objects.create(school=school, name=name, preset=key)
        for grade, minimum, points, remark in bands:
            GradeBandDef.all_objects.create(school=school, scheme=scheme, grade=grade, minimum=minimum, points=points, remark=remark)
        return scheme


class GradeBandDef(TenantModel):
    scheme = models.ForeignKey(GradingScheme, on_delete=models.CASCADE, related_name='bands')
    grade = models.CharField(max_length=6)
    minimum = models.DecimalField('Minimum %', max_digits=5, decimal_places=2, validators=[MinValueValidator(0), MaxValueValidator(100)])
    points = models.DecimalField(max_digits=5, decimal_places=2)
    remark = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ['-minimum']

    def __str__(self):
        return f'{self.grade} ≥ {self.minimum}%'


class AnalyticsSettings(TenantModel):
    BASIS = [('POINTS', 'Mean points (KCSE style)'), ('MARKS', 'Total marks'), ('PERCENT', 'Mean percentage')]
    ranking_basis = models.CharField(max_length=8, choices=BASIS, default='POINTS')
    best_n_subjects = models.PositiveSmallIntegerField(default=0, help_text='Rank on the best N subjects (e.g. 7 for KCSE). 0 = all subjects taken.')
    compulsory_subjects = models.ManyToManyField(Subject, blank=True, related_name='+',
                                                 help_text='Always counted in the best-N calculation (e.g. Mathematics, English, Kiswahili).')
    min_subjects_ranked = models.PositiveSmallIntegerField(default=1, help_text='Learners with fewer subjects are listed but not ranked.')
    show_positions_to_families = models.BooleanField(default=True)
    show_class_size = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school'], name='uq_analytics_settings_school')]


class SubjectAllocation(TenantModel):
    """Who teaches which subject in which stream (for teacher analysis)."""
    stream = models.ForeignKey(Stream, on_delete=models.CASCADE, related_name='subject_allocations')
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name='allocations')
    teacher = models.ForeignKey(StaffMember, on_delete=models.CASCADE, related_name='subject_allocations')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'stream', 'subject'], name='uq_subject_allocation')]
        ordering = ['stream__class_level__name', 'stream__name', 'subject__name']


class PerformanceTarget(TenantModel):
    """Target mean points for a class (and optionally a subject), used for value-added reporting."""
    class_level = models.ForeignKey(ClassLevel, on_delete=models.CASCADE, related_name='performance_targets')
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, null=True, blank=True, related_name='performance_targets')
    target_points = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school', 'class_level', 'subject'], name='uq_performance_target')]


class ExamAnalysisConfig(TenantModel):
    """The official comparison for an exam, chosen by an analysis admin (used by everyone, slips and families)."""
    exam = models.OneToOneField('school.Examination', on_delete=models.CASCADE, related_name='analysis_config')
    compare_with = models.ForeignKey('school.Examination', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    no_comparison = models.BooleanField(default=False)
    set_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')


class ClassPaperRule(TenantModel):
    """How many papers (subjects) learners in a class sit, set by an exam analysis admin.

    papers_to_sit is the number counted for the mean and ranking (best N with compulsory papers first);
    learners who sit fewer than min_papers_ranked are listed but not ranked.
    """
    class_level = models.OneToOneField(ClassLevel, on_delete=models.CASCADE, related_name='paper_rule')
    papers_to_sit = models.PositiveSmallIntegerField('Papers to be sat', help_text='Number of papers each learner sits and that count for the mean.')
    min_papers_ranked = models.PositiveSmallIntegerField('Minimum papers to be ranked', default=1)
    compulsory_subjects = models.ManyToManyField(Subject, blank=True, related_name='+', help_text='Papers every learner must sit (always counted).')
    set_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    def __str__(self):
        return f'{self.class_level}: {self.papers_to_sit} papers'


class SubjectOutOf(TenantModel):
    """What one subject's paper was marked out of in one exam (set by the subject teacher). Raw marks are entered out of this and
    converted to a percentage for analysis, grading, ranking and report cards."""
    examination = models.ForeignKey('school.Examination', on_delete=models.CASCADE, related_name='subject_out_of')
    subject = models.ForeignKey('school.Subject', on_delete=models.CASCADE, related_name='+')
    written_out_of = models.PositiveSmallIntegerField('Written paper out of', null=True, blank=True)
    project_out_of = models.PositiveSmallIntegerField('Project out of', null=True, blank=True)
    set_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['examination', 'subject'], name='uq_subject_out_of')]
