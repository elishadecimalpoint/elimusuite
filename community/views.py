import calendar as pycal
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q, Max, Sum
from django.http import HttpResponseForbidden, Http404
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission
from school.models import (
    SchoolProfile, SchoolMembership, Student, Guardian, StaffMember, Term, AuditEvent, ClassLevel, Stream,
)
from school.tenant import set_current_school_id, reset_current_school_id
from .forms import AdmissionForm, PublicAdmissionForm, LeaveRequestForm, LeaveTypeForm, FacilityForm, BookingForm, EventForm
from .models import (
    AdmissionApplication, LeaveType, LeaveRequest, Conversation, Message, ConversationRead,
    Facility, FacilityBooking, FacilityIssue, SchoolEvent,
)

User = get_user_model()


def _audit(request, action, model, ref, details=''):
    AuditEvent.objects.create(user=request.user, action=action, model_name=model, object_reference=str(ref),
                              details=details[:2000], ip_address=request.META.get('REMOTE_ADDR'))


# ================================================================== Admissions
def public_apply(request, school_id):
    """Public online application form for one active school (no login)."""
    school = SchoolProfile.objects.filter(pk=school_id, status='ACTIVE').first()
    if not school:
        raise Http404
    token = set_current_school_id(school.pk)
    try:
        form = PublicAdmissionForm(request.POST or None, request.FILES or None, school=school)
        if request.method == 'POST' and form.is_valid():
            app = form.save(commit=False)
            app.school = school
            app.source = 'ONLINE'
            app.save()
            return render(request, 'community/apply_done.html', {'school': school, 'app': app})
        return render(request, 'community/apply.html', {'school': school, 'form': form})
    finally:
        reset_current_school_id(token)


@permission_required('admissions.manage')
def admission_list(request):
    apps = AdmissionApplication.objects.select_related('class_applied')
    status = request.GET.get('status', '')
    if status:
        apps = apps.filter(status=status)
    q = request.GET.get('q', '').strip()
    if q:
        apps = apps.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(reference__icontains=q) | Q(guardian_phone__icontains=q))
    counts = dict(AdmissionApplication.objects.values_list('status').annotate(n=Count('id')))
    public_url = request.build_absolute_uri(f'/apply/{request.current_school.pk}/') if request.current_school else ''
    return render(request, 'community/admission_list.html', {'apps': apps[:300], 'status': status, 'q': q, 'counts': counts,
                                                              'statuses': AdmissionApplication.STATUS, 'public_url': public_url})


@permission_required('admissions.manage')
def admission_create(request):
    form = AdmissionForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        app = form.save(commit=False)
        app.source = 'OFFICE'
        app.save()
        messages.success(request, f'Application {app.reference} recorded.')
        return redirect('admission_detail', pk=app.pk)
    return render(request, 'community/admission_form.html', {'form': form})


@permission_required('admissions.manage')
def admission_detail(request, pk):
    app = get_object_or_404(AdmissionApplication.objects.select_related('class_applied', 'enrolled_student'), pk=pk)
    streams = Stream.objects.filter(class_level=app.class_applied)
    return render(request, 'community/admission_detail.html', {'app': app, 'streams': streams, 'statuses': AdmissionApplication.STATUS})


@permission_required('admissions.manage')
@require_POST
def admission_action(request, pk):
    app = get_object_or_404(AdmissionApplication, pk=pk)
    action = request.POST.get('action')
    if app.status == 'ENROLLED':
        messages.error(request, 'This applicant is already enrolled.')
        return redirect('admission_detail', pk=pk)
    if action == 'status':
        new = request.POST.get('status')
        if new in dict(AdmissionApplication.STATUS) and new != 'ENROLLED':
            app.status = new
            app.notes = (request.POST.get('notes') or app.notes)[:4000]
            raw = request.POST.get('interview_at')
            if raw:
                from django.utils.dateparse import parse_datetime
                dt = parse_datetime(raw)
                app.interview_at = timezone.make_aware(dt) if dt and timezone.is_naive(dt) else dt
            app.decided_by = request.user
            app.save()
            _audit(request, f'Admission status {new}', 'AdmissionApplication', app.reference)
            messages.success(request, f'Status updated to {app.get_status_display().lower()}.')
    elif action == 'enrol':
        if not request_has_permission(request, 'students.register'):
            return HttpResponseForbidden('Enrolling requires permission to register students.')
        stream = Stream.objects.filter(pk=request.POST.get('stream') or 0, class_level=app.class_applied).first()
        from school.views import generate_admission_number
        with transaction.atomic():
            student = Student.objects.create(
                admission_number=generate_admission_number(), first_name=app.first_name, middle_name=app.middle_name,
                last_name=app.last_name, date_of_birth=app.date_of_birth, gender=app.gender if app.gender in ('F', 'M', 'OTHER') else '',
                class_level=app.class_applied, stream=stream, notes=f'Enrolled from application {app.reference}. {app.special_needs}'.strip())
            guardian = Guardian.objects.filter(phone=app.guardian_phone).first() or Guardian.objects.create(
                full_name=app.guardian_name, relationship=app.guardian_relationship, phone=app.guardian_phone, email=app.guardian_email)
            student.guardians.add(guardian)
            app.status, app.enrolled_student, app.decided_by = 'ENROLLED', student, request.user
            app.save()
        _audit(request, 'Enrolled applicant', 'Student', student.admission_number, app.reference)
        messages.success(request, f'Enrolled as {student.admission_number}.')
        return redirect('student_detail', pk=student.pk)
    return redirect('admission_detail', pk=pk)


def admission_file(request, pk, which):
    from academics.views_teaching import _send_file
    if not request.user.is_authenticated or not request_has_permission(request, 'admissions.manage'):
        return HttpResponseForbidden('Not allowed.')
    app = get_object_or_404(AdmissionApplication, pk=pk)
    return _send_file(app.birth_certificate if which == 'birth' else app.report_form)


# ================================================================== Leave
def _me(request):
    return StaffMember.objects.filter(user=request.user).first()


def leave_balances(staff, year):
    taken = dict(LeaveRequest.objects.filter(staff=staff, status='APPROVED', start_date__year=year)
                 .values_list('leave_type').annotate(d=Sum('days')))
    return [{'type': t, 'taken': taken.get(t.pk, 0), 'left': (t.days_per_year - taken.get(t.pk, 0)) if t.days_per_year else None}
            for t in LeaveType.objects.filter(active=True)]


@permission_required('leave.request')
def leave_list(request):
    me = _me(request)
    approver = request_has_permission(request, 'leave.approve')
    if not LeaveType.objects.exists() and approver:
        for name, days, doc in [('Annual leave', 30, False), ('Sick leave', 30, True), ('Maternity leave', 90, True),
                                ('Paternity leave', 14, False), ('Compassionate leave', 5, False), ('Study leave', 0, True)]:
            LeaveType.objects.create(name=name, days_per_year=days, requires_document=doc)
    form = LeaveRequestForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and request.POST.get('form') == 'request':
        if not me:
            messages.error(request, 'Your account is not linked to a staff record. Ask the administrator to link it under Staff.')
        elif form.is_valid():
            leave = form.save(commit=False)
            leave.staff = me
            if leave.leave_type.requires_document and not leave.document:
                form.add_error('document', f'{leave.leave_type.name} needs a supporting document.')
            else:
                try:
                    leave.save()
                    messages.success(request, f'Leave requested: {leave.days} working day(s).')
                    return redirect('leave_list')
                except Exception as exc:
                    form.add_error(None, '; '.join(getattr(exc, 'messages', [str(exc)])))
    mine = LeaveRequest.objects.filter(staff=me).select_related('leave_type') if me else []
    pending = LeaveRequest.objects.filter(status='PENDING').select_related('staff', 'leave_type', 'relief_staff') if approver else []
    today = timezone.localdate()
    on_leave = LeaveRequest.objects.filter(status='APPROVED', start_date__lte=today, end_date__gte=today).select_related('staff', 'leave_type') if approver else []
    return render(request, 'community/leave.html', {
        'form': form, 'mine': mine, 'pending': pending, 'on_leave': on_leave, 'approver': approver, 'me': me,
        'balances': leave_balances(me, today.year) if me else [], 'type_form': LeaveTypeForm(),
        'types': LeaveType.objects.all()})


@permission_required('leave.approve')
@require_POST
def leave_decide(request, pk):
    leave = get_object_or_404(LeaveRequest, pk=pk, status='PENDING')
    if leave.staff.user_id == request.user.pk:
        messages.error(request, 'You cannot approve your own leave.')
        return redirect('leave_list')
    decision = request.POST.get('decision')
    if decision in ('APPROVED', 'REJECTED'):
        leave.status, leave.decided_by, leave.decided_at = decision, request.user, timezone.now()
        leave.decision_comment = request.POST.get('comment', '')[:255]
        leave.save()
        _audit(request, f'Leave {decision.lower()}', 'LeaveRequest', leave.pk, f'{leave.staff} {leave.start_date}–{leave.end_date}')
        messages.success(request, 'Decision saved.')
    return redirect('leave_list')


@permission_required('leave.request')
@require_POST
def leave_cancel(request, pk):
    leave = get_object_or_404(LeaveRequest, pk=pk, staff__user=request.user)
    if leave.status == 'PENDING' or (leave.status == 'APPROVED' and leave.start_date > timezone.localdate()):
        leave.status = 'CANCELLED'
        leave.save()
        messages.success(request, 'Leave cancelled.')
    else:
        messages.error(request, 'Leave that has started cannot be cancelled here.')
    return redirect('leave_list')


@permission_required('leave.approve')
@require_POST
def leave_type_add(request):
    form = LeaveTypeForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, 'Leave type saved.')
    else:
        messages.error(request, 'Could not save leave type.')
    return redirect('leave_list')


# ================================================================== Messages
def _can_message(request):
    return request.user.is_authenticated and (request_has_permission(request, 'messages.use') or request_has_permission(request, 'portal.view'))


def _school_users(request):
    """People this user may message inside the active school."""
    school = request.current_school
    staff_ids = set(SchoolMembership.objects.filter(school=school, is_active=True).values_list('user_id', flat=True))
    staff = User.objects.filter(pk__in=staff_ids, is_active=True)
    if getattr(request, 'portal_user', False):
        return staff.order_by('first_name', 'username')  # families can write to school staff only
    family_ids = set(Guardian.objects.exclude(user=None).values_list('user_id', flat=True))
    return User.objects.filter(Q(pk__in=staff_ids) | Q(pk__in=family_ids), is_active=True).exclude(pk=request.user.pk).order_by('first_name', 'username')


def message_inbox(request):
    if not _can_message(request):
        return permission_required('messages.use')(lambda r: None)(request)
    convs = (Conversation.objects.filter(participants=request.user).prefetch_related('participants')
             .annotate(n=Count('messages')).order_by('-last_message_at'))
    reads = dict(ConversationRead.objects.filter(user=request.user).values_list('conversation_id', 'last_read_at'))
    rows = [{'c': c, 'unread': reads.get(c.pk) is None or c.last_message_at > reads[c.pk],
             'others': [p for p in c.participants.all() if p.pk != request.user.pk]} for c in convs[:200]]
    return render(request, 'community/inbox.html', {'rows': rows})


def message_new(request):
    if not _can_message(request):
        return permission_required('messages.use')(lambda r: None)(request)
    people = _school_users(request)
    if request.method == 'POST':
        ids = [int(x) for x in request.POST.getlist('to') if x.isdigit()]
        recipients = list(people.filter(pk__in=ids))
        subject, body = request.POST.get('subject', '').strip()[:160], request.POST.get('body', '').strip()[:10000]
        if not recipients or not subject or not body:
            messages.error(request, 'Choose at least one recipient and write a subject and message.')
        else:
            with transaction.atomic():
                conv = Conversation.objects.create(subject=subject, created_by=request.user)
                conv.participants.add(request.user, *recipients)
                Message.objects.create(conversation=conv, sender=request.user, body=body)
                ConversationRead.objects.update_or_create(conversation=conv, user=request.user, defaults={'last_read_at': timezone.now()})
            return redirect('message_thread', pk=conv.pk)
    return render(request, 'community/message_new.html', {'people': people[:500], 'preselect': request.GET.get('to', '')})


def message_thread(request, pk):
    if not _can_message(request):
        return permission_required('messages.use')(lambda r: None)(request)
    conv = get_object_or_404(Conversation.objects.prefetch_related('participants'), pk=pk, participants=request.user)
    if request.method == 'POST':
        body = request.POST.get('body', '').strip()[:10000]
        if body:
            Message.objects.create(conversation=conv, sender=request.user, body=body)
            conv.last_message_at = timezone.now()
            conv.save(update_fields=['last_message_at', 'updated_at'])
        return redirect('message_thread', pk=conv.pk)
    ConversationRead.objects.update_or_create(conversation=conv, user=request.user, defaults={'last_read_at': timezone.now()})
    return render(request, 'community/thread.html', {'conv': conv, 'msgs': conv.messages.select_related('sender')})


# ================================================================== Facilities
@permission_required('facilities.view')
def facility_list(request):
    can_manage = request_has_permission(request, 'facilities.manage')
    facilities = Facility.objects.annotate(open_issues=Count('issues', filter=Q(issues__status__in=['OPEN', 'FIXING'])))
    kind = request.POST.get('form') if request.method == 'POST' else None
    booking_form = BookingForm(request.POST if kind == 'booking' else None)
    facility_form = FacilityForm(request.POST if kind == 'facility' else None)
    if request.method == 'POST':
        kind = request.POST.get('form')
        if kind == 'facility' and can_manage and facility_form.is_valid():
            facility_form.save()
            messages.success(request, 'Facility saved.')
            return redirect('facility_list')
        if kind == 'booking' and booking_form.is_valid():
            b = booking_form.save(commit=False)
            b.booked_by = request.user
            try:
                b.save()
                messages.success(request, 'Booked.')
                return redirect('facility_list')
            except Exception as exc:
                booking_form.add_error(None, '; '.join(getattr(exc, 'messages', [str(exc)])))
        if kind == 'issue':
            f = get_object_or_404(Facility, pk=request.POST.get('facility'))
            text = request.POST.get('description', '').strip()
            if text:
                FacilityIssue.objects.create(facility=f, description=text[:2000], reported_by=request.user)
                messages.success(request, 'Issue reported.')
            return redirect('facility_list')
    now = timezone.now()
    upcoming = FacilityBooking.objects.filter(status='CONFIRMED', end__gte=now).select_related('facility', 'booked_by')[:50]
    issues = FacilityIssue.objects.exclude(status='RESOLVED').select_related('facility', 'reported_by')[:50]
    return render(request, 'community/facilities.html', {'facilities': facilities, 'upcoming': upcoming, 'issues': issues,
                                                          'booking_form': booking_form, 'facility_form': facility_form, 'can_manage': can_manage})


@permission_required('facilities.view')
@require_POST
def booking_cancel(request, pk):
    b = get_object_or_404(FacilityBooking, pk=pk)
    if b.booked_by_id != request.user.pk and not request_has_permission(request, 'facilities.manage'):
        return HttpResponseForbidden('You can only cancel your own bookings.')
    b.status = 'CANCELLED'
    b.save()
    messages.success(request, 'Booking cancelled.')
    return redirect('facility_list')


@permission_required('facilities.manage')
@require_POST
def facility_issue_update(request, pk):
    issue = get_object_or_404(FacilityIssue, pk=pk)
    new = request.POST.get('status')
    if new in ('OPEN', 'FIXING', 'RESOLVED'):
        issue.status = new
        issue.resolved_at = timezone.now() if new == 'RESOLVED' else None
        issue.save()
    return redirect('facility_list')


# ================================================================== Calendar
def _visible_events(request):
    qs = SchoolEvent.objects.all()
    if request_has_permission(request, 'calendar.view'):
        return qs
    guardian = Guardian.objects.filter(user=request.user).exists()
    return qs.filter(audience__in=['ALL', 'PARENTS' if guardian else 'STUDENTS'])


def calendar_home(request):
    if not request.user.is_authenticated or not (request_has_permission(request, 'calendar.view') or request_has_permission(request, 'portal.view')):
        return permission_required('calendar.view')(lambda r: None)(request)
    today = timezone.localdate()
    try:
        year, month = int(request.GET.get('y', today.year)), int(request.GET.get('m', today.month))
        first = date(year, month, 1)
    except ValueError:
        first = today.replace(day=1)
    last = date(first.year, first.month, pycal.monthrange(first.year, first.month)[1])
    can_manage = request_has_permission(request, 'calendar.manage')
    form = EventForm(request.POST or None)
    if request.method == 'POST' and can_manage and form.is_valid():
        ev = form.save(commit=False)
        ev.created_by = request.user
        ev.save()
        messages.success(request, 'Event added.')
        return redirect(f'/calendar/?y={ev.start_date.year}&m={ev.start_date.month}')
    events = list(_visible_events(request).filter(start_date__lte=last).filter(Q(end_date__gte=first) | Q(end_date__isnull=True, start_date__gte=first)))
    # Term dates appear automatically.
    for t in Term.objects.filter(start_date__lte=last, end_date__gte=first).select_related('academic_year'):
        for d, label in ((t.start_date, f'{t.name} opens'), (t.end_date, f'{t.name} closes')):
            if first <= d <= last:
                events.append(SchoolEvent(title=label, kind='ACADEMIC', start_date=d))
    weeks = []
    for week in pycal.Calendar(firstweekday=0).monthdatescalendar(first.year, first.month):
        weeks.append([{'date': d, 'in_month': d.month == first.month, 'today': d == today,
                       'events': [e for e in events if e.start_date <= d <= e.last_date]} for d in week])
    prev_m = (first - timedelta(days=1)).replace(day=1)
    next_m = last + timedelta(days=1)
    upcoming = _visible_events(request).filter(start_date__gte=today)[:10]
    return render(request, 'community/calendar.html', {'weeks': weeks, 'first': first, 'prev_m': prev_m, 'next_m': next_m,
                                                        'form': form, 'can_manage': can_manage, 'upcoming': upcoming})


@permission_required('calendar.manage')
@require_POST
def event_delete(request, pk):
    ev = get_object_or_404(SchoolEvent, pk=pk)
    ev.delete()
    messages.success(request, 'Event deleted.')
    return redirect('calendar_home')


def leave_file(request, pk):
    from academics.views_teaching import _send_file
    if not request.user.is_authenticated:
        return redirect('login')
    leave = get_object_or_404(LeaveRequest, pk=pk)
    if not (leave.staff.user_id == request.user.pk or request_has_permission(request, 'leave.approve')):
        return HttpResponseForbidden('Not allowed.')
    return _send_file(leave.document)
