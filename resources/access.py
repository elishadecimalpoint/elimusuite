"""Who may see and download what in the resource library."""
from django.db.models import Q
from django.utils import timezone

from school.models import SchoolMembership, Student, Guardian
from .models import Collection, Membership, SchoolLicence, LibrarySettings

STAFF_EXCLUDED_ROLES = {'student', 'guardian'}


def registered_staff_school(user):
    """A school where the user is active a teacher (registered by the school), or None."""
    if not user or not user.is_authenticated:
        return None
    for m in SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').select_related('school').prefetch_related('roles'):
        codes = {r.code for r in m.roles.all()}
        if 'teacher' in codes:
            return m.school
    return None


def user_school_ids(user):
    """Schools the user belongs to (staff membership or linked learner / parent record)."""
    if not user or not user.is_authenticated:
        return set()
    ids = set(SchoolMembership.objects.filter(user=user, is_active=True, school__status='ACTIVE').values_list('school_id', flat=True))
    ids |= set(Student.all_objects.filter(user=user).values_list('school_id', flat=True))
    ids |= set(Guardian.all_objects.filter(user=user).values_list('school_id', flat=True))
    return ids


def is_library_admin(user):
    return bool(user and user.is_authenticated and user.is_superuser)


def can_manage_school_resources(request):
    from school.access_control import request_has_permission
    return bool(request.user.is_authenticated and getattr(request, 'current_school', None)
                and (request.user.is_superuser or request_has_permission(request, 'resources.manage')))


def access_summary(request):
    """Cached per request: membership, licence and overall member access."""
    cached = getattr(request, '_resource_access', None)
    if cached is not None:
        return cached
    user = request.user
    schools = user_school_ids(user)
    today = timezone.localdate()
    licence = SchoolLicence.objects.filter(school_id__in=schools, starts_on__lte=today, expires_on__gte=today).order_by('-expires_on').first() if schools else None
    membership = Membership.current_for(user)
    cfg = LibrarySettings.load()
    staff_school = registered_staff_school(user) if cfg.free_for_school_staff else None
    free_member = bool(cfg.free_membership and user.is_authenticated)
    summary = {
        'schools': schools, 'membership': membership, 'licence': licence, 'staff_school': staff_school, 'free_member': free_member,
        'member': bool(is_library_admin(user) or membership or licence or staff_school or free_member),
        'admin': is_library_admin(user),
    }
    request._resource_access = summary
    return summary


def visible_collections(request):
    """Published platform collections plus the user's own schools' collections."""
    acc = access_summary(request)
    qs = Collection.objects.filter(published=True)
    if acc['admin']:
        return Collection.objects.filter(Q(published=True) | Q(school__isnull=True))
    return qs.filter(Q(school__isnull=True) | Q(shared=True) | Q(school_id__in=acc['schools']))


def can_download(request, rfile):
    c = rfile.collection
    acc = access_summary(request)
    if c.school_id:
        if acc['admin'] or c.school_id in acc['schools']:
            return True
        return bool(c.shared and c.published and (rfile.free_preview or acc['member']))
    if not c.published and not acc['admin']:
        return False
    return c.access == 'FREE' or rfile.free_preview or acc['member']
