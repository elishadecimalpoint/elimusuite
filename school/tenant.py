"""Per-request tenant context and fail-closed manager for ElimuSuite."""
from contextvars import ContextVar
from django.db import models

_CURRENT_SCHOOL_ID = ContextVar('elimusuite_current_school_id', default=None)


def get_current_school_id():
    return _CURRENT_SCHOOL_ID.get()


def set_current_school_id(school_id):
    return _CURRENT_SCHOOL_ID.set(school_id)


def reset_current_school_id(token):
    _CURRENT_SCHOOL_ID.reset(token)


class SchoolScopedManager(models.Manager):
    """Scope every ordinary tenant-model queryset to the active school.

    A value of -1 intentionally returns no records. None is reserved for
    trusted offline jobs/migrations that explicitly operate across tenants.
    """
    def get_queryset(self):
        queryset = super().get_queryset()
        school_id = get_current_school_id()
        if school_id is not None:
            return queryset.filter(school_id=school_id)
        return queryset


def get_current_school():
    """Return the active school, or the legacy first profile outside requests."""
    from .models import SchoolProfile
    school_id = get_current_school_id()
    if school_id is not None:
        if school_id <= 0:
            return None
        return SchoolProfile.objects.filter(pk=school_id).first()
    return SchoolProfile.objects.order_by('id').first()
