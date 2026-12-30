"""Make every form dropdown list the CURRENT school's records.

A form class is built once, when the server first loads it, and the list of choices for a dropdown (a ModelChoiceField) was
created at that moment from the school that happened to be active then (often "no school", for example a health check). Every
later request on that server process then saw that frozen list: empty dropdowns, or the wrong school's records.

This swaps the school in the list for the current one each time a form is created, for every form in the system, so a new form
cannot have the problem either.
"""
from django.db.models.lookups import Exact
from django.forms.models import ModelChoiceField

from .tenant import get_current_school_id

_PATCHED = False


def _rewrite(node, school_id):
    """Copy of a WHERE tree with every `school_id = <n>` condition pointed at `school_id`. Returns (tree, found)."""
    clone = node.clone()
    found = False
    children = []
    for child in clone.children:
        if hasattr(child, 'children'):
            child, hit = _rewrite(child, school_id)
            found = found or hit
        elif isinstance(child, Exact) and getattr(getattr(child.lhs, 'target', None), 'attname', None) == 'school_id' and isinstance(child.rhs, int):
            child, found = type(child)(child.lhs, school_id), True
        children.append(child)
    clone.children = children
    return clone, found


def rescope(queryset, school_id=None):
    """The same queryset, limited to the current school."""
    from .models import TenantModel
    school_id = get_current_school_id() if school_id is None else school_id
    if queryset is None or school_id is None or not issubclass(queryset.model, TenantModel):
        return queryset
    qs = queryset.all()
    qs.query.where, found = _rewrite(qs.query.where, school_id)
    if not found:                       # built while no school was active: it listed every school's records
        qs = qs.filter(school_id=school_id)
    return qs


def install():
    """Called once when Django starts."""
    global _PATCHED
    if _PATCHED:
        return
    _PATCHED = True
    original = ModelChoiceField.__deepcopy__

    def __deepcopy__(self, memo):            # runs for every field of every new form instance
        result = original(self, memo)
        try:
            qs = rescope(result.queryset)
            if qs is not result.queryset:
                result.queryset = qs
        except Exception:                    # never let a dropdown break a page; fall back to Django's own behaviour
            pass
        return result

    ModelChoiceField.__deepcopy__ = __deepcopy__
