"""CBC portfolios: evidence of a learner's work (photos of projects, scanned work, PDFs) with the competency level shown."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, Subject


class PortfolioEntry(TenantModel):
    LEVELS = [('EE', 'Exceeding expectations'), ('ME', 'Meeting expectations'), ('AE', 'Approaching expectations'), ('BE', 'Below expectations')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='portfolio_entries')
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True, blank=True, related_name='portfolio_entries',
                                verbose_name='Learning area')
    strand = models.CharField('Strand / sub-strand', max_length=160, blank=True)
    title = models.CharField(max_length=160)
    description = models.TextField('What the learner did', blank=True)
    level = models.CharField('Competency level', max_length=2, choices=LEVELS, blank=True)
    teacher_comment = models.CharField(max_length=300, blank=True)
    date = models.DateField(default=timezone.localdate)
    share_with_parents = models.BooleanField('Parents can see this in the parent portal', default=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-date', '-created_at']
        verbose_name_plural = 'portfolio entries'

    def __str__(self):
        return f'{self.student} — {self.title}'


class PortfolioFile(TenantModel):
    entry = models.ForeignKey(PortfolioEntry, on_delete=models.CASCADE, related_name='files')
    file = models.FileField(upload_to='portfolio/%Y/%m/', max_length=255)
    kind = models.CharField(max_length=6, choices=[('IMAGE', 'Photo'), ('PDF', 'PDF document')])
    original_name = models.CharField(max_length=160, blank=True)
    size = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['id']

    @property
    def is_image(self):
        return self.kind == 'IMAGE'
