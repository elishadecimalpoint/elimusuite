"""Questions generated strictly from curriculum designs and notes held in the Resources module."""
from django.conf import settings
from django.db import models

from school.models import TenantModel, Subject, ClassLevel


class SourceText(models.Model):
    """Text extracted from one resource-library file (curriculum design, notes…)."""
    STATUS = [('OK', 'Indexed'), ('EMPTY', 'No readable text'), ('ERROR', 'Could not read')]
    rfile = models.OneToOneField('resources.ResourceFile', on_delete=models.CASCADE, related_name='ai_text')
    status = models.CharField(max_length=6, choices=STATUS, default='OK')
    chars = models.PositiveIntegerField(default=0)
    pages = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True)
    file_size = models.PositiveIntegerField(default=0)
    extracted_at = models.DateTimeField(auto_now=True)


class SourceChunk(models.Model):
    rfile = models.ForeignKey('resources.ResourceFile', on_delete=models.CASCADE, related_name='ai_chunks')
    n = models.PositiveIntegerField()
    page = models.PositiveIntegerField(default=0)
    heading = models.CharField(max_length=200, blank=True)
    text = models.TextField()

    class Meta:
        ordering = ['rfile_id', 'n']


class QuestionSet(TenantModel):
    title = models.CharField(max_length=160)
    subject = models.ForeignKey(Subject, on_delete=models.SET_NULL, null=True)
    class_level = models.ForeignKey(ClassLevel, on_delete=models.SET_NULL, null=True)
    topic = models.CharField('Strand / sub-strand / topic', max_length=255)
    kinds = models.JSONField(default=list)
    difficulty = models.CharField(max_length=10, default='medium')
    provider = models.CharField(max_length=20, default='ai')      # ai | offline
    questions = models.JSONField(default=list)
    excerpts = models.JSONField(default=list)                     # [{n, file_id, title, page, text}]
    sources = models.ManyToManyField('resources.ResourceFile', blank=True, related_name='+')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    imported_exam = models.ForeignKey('academics.OnlineExam', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.title

    @property
    def total_marks(self):
        return sum(float(q.get('marks') or 1) for q in self.questions)
