"""Resolve one active school per request and fail closed when access is absent."""
from django.http import HttpResponseForbidden
from django.shortcuts import redirect
from django.utils import timezone
from .models import SchoolProfile, SchoolMembership, Student, Guardian
from .tenant import set_current_school_id, reset_current_school_id
from .access_control import permissions_for_membership
from .subscription import expire_trials

EXEMPT_PREFIXES = (
    '/accounts/login/', '/accounts/logout/', '/schools/register/', '/schools/pending/',
    '/schools/select/', '/schools/no-access/', '/admin/', '/static/', '/media/',
    '/favicon.ico', '/favicon.svg', '/health/', '/verify/', '/payments/callback/', '/apply/', '/manifest.webmanifest', '/sw.js', '/.well-known/',
    '/resources/', '/membership/', '/payments/library/', '/groups/', '/help/', '/jobs/', '/api/', '/site/',
)


class SchoolTenantMiddleware:
    """Assigns the active tenant before any view query executes.

    Superusers can switch between active schools. Ordinary users can only access
    a school where they have an active membership, or their linked portal record.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info or '/'
        request.current_school = None
        request.school_membership = None
        request.school_permissions = set()
        request.portal_user = False
        user = getattr(request, 'user', None)
        profile_status = None
        redirect_to = None

        if user and user.is_authenticated:
            expire_trials()
            if user.is_superuser:
                chosen_id = request.session.get('active_school_id')
                school_qs = SchoolProfile.objects.all().order_by('id')
                school = school_qs.filter(pk=chosen_id, status='ACTIVE').first() if chosen_id else None
                if school is None:
                    school = school_qs.filter(status='ACTIVE').first()
                    if school:
                        request.session['active_school_id'] = school.pk
                request.current_school = school
                request.school_permissions = {'*'}
            else:
                all_memberships = list(
                    SchoolMembership.objects.filter(user=user)
                    .select_related('school').prefetch_related('roles')
                    .order_by('school__name')
                )
                memberships = [m for m in all_memberships if m.is_active]
                active_memberships = [m for m in memberships if m.school.status == 'ACTIVE']
                chosen_id = request.session.get('active_school_id')
                selected_membership = next((m for m in active_memberships if m.school_id == chosen_id), None)
                if selected_membership is None and len(active_memberships) == 1:
                    selected_membership = active_memberships[0]
                if selected_membership is None and len(active_memberships) > 1:
                    if not path.startswith('/schools/select/') and not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                        redirect_to = '/schools/select/'
                elif selected_membership is not None:
                    request.current_school = selected_membership.school
                    request.school_membership = selected_membership
                    request.session['active_school_id'] = selected_membership.school_id
                    request.school_permissions = permissions_for_membership(selected_membership)
                elif memberships:
                    pending_membership = next((m for m in memberships if m.school.status == 'PENDING'), None)
                    suspended_membership = next((m for m in memberships if m.school.status == 'SUSPENDED'), None)
                    if pending_membership:
                        request.current_school = pending_membership.school
                        profile_status = 'PENDING'
                    elif suspended_membership:
                        request.current_school = suspended_membership.school
                        profile_status = 'SUSPENDED'
                else:
                    if all_memberships:
                        # A disabled membership must revoke access, including portal-only fallback.
                        if not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                            redirect_to = '/schools/no-access/'
                    else:
                        # Linked parent/student records without an explicit membership get portal-only access.
                        student_school_id = Student.all_objects.filter(user=user).values_list('school_id', flat=True).first()
                        guardian_school_id = Guardian.all_objects.filter(user=user).values_list('school_id', flat=True).first()
                        portal_school_id = student_school_id or guardian_school_id
                        if portal_school_id:
                            request.current_school = SchoolProfile.objects.filter(pk=portal_school_id).first()
                            request.portal_user = bool(request.current_school and request.current_school.status == 'ACTIVE')
                            request.school_permissions = {'portal.view'} if request.portal_user else set()
                        elif user.is_staff:
                            # Legacy staff accounts need to be explicitly assigned a role by a superuser.
                            if not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                                redirect_to = '/schools/no-access/'
                        elif not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                            # Library members (no school at all) land in the resource library.
                            redirect_to = '/resources/'

                if profile_status == 'PENDING' and not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                    redirect_to = '/schools/pending/'
                elif profile_status == 'SUSPENDED' and not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                    token = set_current_school_id(-1)
                    try:
                        return HttpResponseForbidden('This school account is suspended. Contact esedu support.')
                    finally:
                        reset_current_school_id(token)
        # Anonymous and users with no tenant deliberately see empty tenant querysets.
        school_id = request.current_school.pk if request.current_school and request.current_school.status == 'ACTIVE' else -1
        token = set_current_school_id(school_id)
        try:
            if redirect_to and not any(path.startswith(x) for x in EXEMPT_PREFIXES):
                return redirect(redirect_to)
            return self.get_response(request)
        finally:
            reset_current_school_id(token)
