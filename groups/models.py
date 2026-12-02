"""Groups of schools (a sponsor, diocese, chain or county office) with a combined dashboard for the group's administrators."""
from django.conf import settings
from django.db import models

from school.models import SchoolProfile, TimeStamped


class SchoolGroup(TimeStamped):
    name = models.CharField(max_length=140, unique=True)
    description = models.CharField(max_length=200, blank=True)
    schools = models.ManyToManyField(SchoolProfile, related_name='school_groups', blank=True)
    admins = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='school_groups_admin', blank=True,
                                    help_text='These users see the combined dashboard (read-only figures for every school in the group).')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name
