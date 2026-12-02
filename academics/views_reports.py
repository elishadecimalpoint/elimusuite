"""Report card workflow: generate → edit (draft) → ready for review → publish → verify."""
from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse, HttpResponseForbidden, Http404
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission
from school.models import Term, ClassLevel, Stream, AuditEvent, SchoolProfile, Guardian, Student
from school.tenant import set_current_school_id, reset_current_school_id
from .forms import ClassTeacherForm
from .models import ReportCard, ClassTeacher, RUBRIC, RUBRIC_CHOICES
from . import services


def _audit(request, action, ref, details=''):
    AuditEvent.objects.create(user=request.user, action=action, model_name='ReportCard',
                              object_reference=str(ref), details=details[:2000],
                              ip_address=request.META.get('REMOTE_ADDR'))


def _default_term():
    return Term.objects.filter(is_current=True).first() or Term.objects.order_by('-start_date').first()


@permission_required('reportcards.view')
def report_card_list(request):
    terms = Term.objects.select_related('academic_year').order_by('-start_date')
    term = terms.filter(pk=request.GET.get('term')).first() if request.GET.get('term') else _default_term()
    levels = ClassLevel.objects.order_by('name')
    level = levels.filter(pk=request.GET.get('class_level')).first() if request.GET.get('class_level') else None
    streams = Stream.objects.select_related('class_level').order_by('class_level__name', 'name')
    stream = streams.filter(pk=request.GET.get('stream')).first() if request.GET.get('stream') else None
    cards = ReportCard.objects.select_related('student', 'class_level', 'stream', 'term')
    if term:
        cards = cards.filter(term=term)
    if level:
        cards = cards.filter(class_level=level)
    if stream:
        cards = cards.filter(stream=stream)
    status = request.GET.get('status', '')
    counts = {r['status']: r['n'] for r in cards.values('status').annotate(n=Count('id'))}
    if status:
        cards = cards.filter(status=status)
    q = request.GET.get('q', '').strip()
    if q:
        cards = cards.filter(Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q) | Q(student__admission_number__icontains=q))
    return render(request, 'academics/report_card_list.html', {
        'terms': terms, 'term': term, 'levels': levels, 'level': level, 'streams': streams, 'stream': stream,
        'cards': cards[:500], 'counts': counts, 'status': status, 'q': q,
        'class_teachers': ClassTeacher.objects.select_related('stream__class_level', 'teacher'),
        'class_teacher_form': ClassTeacherForm(),
        'can_edit': request_has_permission(request, 'reportcards.edit'),
        'can_publish': request_has_permission(request, 'reportcards.publish'),
        'can_manage_academic': request_has_permission(request, 'academic.manage'),
    })


@permission_required('reportcards.edit')
@require_POST
def report_card_generate(request):
    term = get_object_or_404(Term, pk=request.POST.get('term'))
    level = get_object_or_404(ClassLevel, pk=request.POST.get('class_level'))
    stream = Stream.objects.filter(pk=request.POST.get('stream') or 0, class_level=level).first()
    created, total = services.generate_cards(term, level, stream)
    _audit(request, 'Generated report cards', f'{level} {stream or ""} {term}', f'{created} new of {total} learners')
    messages.success(request, f'{created} new report card(s) created for {total} active learner(s).')
    url = reverse('report_card_list') + f'?term={term.pk}&class_level={level.pk}' + (f'&stream={stream.pk}' if stream else '')
    return redirect(url)


@permission_required('academic.manage')
@require_POST
def class_teacher_assign(request):
    form = ClassTeacherForm(request.POST)
    if form.is_valid():
        ClassTeacher.objects.update_or_create(stream=form.cleaned_data['stream'], defaults={'teacher': form.cleaned_data['teacher']})
        messages.success(request, 'Class teacher saved.')
    else:
        messages.error(request, 'Choose a stream and an active staff member.')
    return redirect('report_card_list')


def _neighbours(card):
    ids = list(ReportCard.objects.filter(term=card.term, class_level=card.class_level, stream=card.stream).values_list('pk', flat=True))
    i = ids.index(card.pk) if card.pk in ids else 0
    return (ids[i - 1] if i > 0 else None), (ids[i + 1] if i + 1 < len(ids) else None), i + 1, len(ids)


@permission_required('reportcards.view')
def report_card_edit(request, pk):
    card = get_object_or_404(ReportCard.objects.select_related('student', 'term__academic_year', 'class_level', 'stream'), pk=pk)
    can_edit = request_has_permission(request, 'reportcards.edit')
    can_publish = request_has_permission(request, 'reportcards.publish')
    if request.method == 'POST':
        action = request.POST.get('action', 'save')
        if card.is_locked and action != 'withdraw':
            messages.error(request, 'This report card is published and locked. Withdraw it first to make changes.')
            return redirect('report_card_edit', pk=card.pk)
        if action == 'withdraw':
            if not can_publish:
                return HttpResponseForbidden('Only users who can publish report cards may withdraw them.')
            card.status, card.snapshot = 'DRAFT', {}
            card.save(update_fields=['status', 'snapshot', 'updated_at'])
            _audit(request, 'Withdrew published report card', card.reference)
            messages.warning(request, 'Report card withdrawn. Families can no longer see it.')
            return redirect('report_card_edit', pk=card.pk)
        if not can_edit:
            return HttpResponseForbidden('You do not have permission to edit report cards.')
        services.save_ratings(card, 'COMPETENCY', request.POST)
        services.save_ratings(card, 'VALUE', request.POST)
        services.save_area_comments(card, request.POST)
        card.class_teacher_remark = request.POST.get('class_teacher_remark', '').strip()[:2000]
        if can_publish:  # head teacher's remark is restricted to publishers
            card.head_teacher_remark = request.POST.get('head_teacher_remark', '').strip()[:2000]
        card.save()
        if action == 'review':
            missing = services.missing_items(card)
            if missing:
                messages.error(request, 'Complete the card before sending it for review: ' + '; '.join(missing))
            else:
                from django.utils import timezone
                card.status, card.review_requested_by, card.review_requested_at = 'REVIEW', request.user, timezone.now()
                card.save(update_fields=['status', 'review_requested_by', 'review_requested_at', 'updated_at'])
                _audit(request, 'Report card ready for review', card.reference)
                messages.success(request, 'Marked ready for review.')
        elif action == 'publish':
            if not can_publish:
                return HttpResponseForbidden('Only the principal or school administrator can publish report cards.')
            missing = services.missing_items(card)
            if missing:
                messages.error(request, 'Cannot publish yet: ' + '; '.join(missing))
            else:
                services.publish(card, request.user)
                _audit(request, 'Published report card', card.reference, card.verification_code)
                messages.success(request, 'Published. Families can now see and download this report card.')
        else:
            messages.success(request, 'Saved.')
        nxt = request.POST.get('next_card')
        if nxt and action == 'save_next':
            return redirect('report_card_edit', pk=int(nxt))
        return redirect('report_card_edit', pk=card.pk)

    ctx = services.build_context(card)
    prev_id, next_id, position, total = _neighbours(card)
    school = request.current_school
    return render(request, 'academics/report_card_edit.html', {
        'card': card, 'ctx': ctx, 'missing': services.missing_items(card, ctx), 'rubric': RUBRIC_CHOICES,
        'rubric_key': RUBRIC, 'prev_id': prev_id, 'next_id': next_id, 'position': position, 'total': total,
        'can_edit': can_edit and not card.is_locked, 'can_publish': can_publish,
        'letterhead_incomplete': not (school and school.phone and school.email),
    })


def _verify_url(request, card):
    return request.build_absolute_uri(reverse('report_card_verify', args=[card.verification_code if card.status == 'PUBLISHED' else 'DRAFT']))


@permission_required('reportcards.view')
def report_card_pdf(request, pk):
    card = get_object_or_404(ReportCard.objects.select_related('student', 'term__academic_year', 'class_level', 'stream'), pk=pk)
    return _pdf_response(request, card)


def _pdf_response(request, card):
    pdf = services.render_pdf(card, request.current_school, _verify_url(request, card))
    response = HttpResponse(pdf, content_type='application/pdf')
    disposition = 'attachment' if request.GET.get('download') else 'inline'
    name = f'report-card-{card.student.admission_number}-{card.term.name}'.replace('/', '-').replace(' ', '_')
    response['Content-Disposition'] = f'{disposition}; filename="{name}.pdf"'
    response['X-Frame-Options'] = 'SAMEORIGIN'
    return response


@permission_required('reportcards.publish')
@require_POST
def report_card_bulk_publish(request):
    ids = [int(x) for x in request.POST.getlist('ids') if x.isdigit()]
    done, skipped = 0, 0
    for card in ReportCard.objects.filter(pk__in=ids).exclude(status='PUBLISHED'):
        if services.missing_items(card):
            skipped += 1
            continue
        services.publish(card, request.user)
        _audit(request, 'Published report card', card.reference, 'bulk')
        done += 1
    messages.success(request, f'Published {done} report card(s).' + (f' {skipped} skipped because they are incomplete.' if skipped else ''))
    return redirect(request.POST.get('back') or 'report_card_list')


def report_card_verify(request, code):
    """Public page: confirms a scanned report card is genuine and published."""
    card = None
    if code and code != 'DRAFT':
        token = set_current_school_id(None)  # trusted cross-school lookup by unguessable code
        try:
            card = ReportCard.all_objects.select_related('student', 'term__academic_year', 'class_level', 'stream', 'school').filter(
                verification_code=code.upper(), status='PUBLISHED').first()
        finally:
            reset_current_school_id(token)
    return render(request, 'academics/report_card_verify.html', {'card': card, 'code': code})


def report_card_public_pdf(request, code):
    """Published report card PDF opened from a WhatsApp link. The verification code is unguessable."""
    token = set_current_school_id(None)
    try:
        card = ReportCard.all_objects.select_related('student', 'term__academic_year', 'class_level', 'stream', 'school').filter(
            verification_code=(code or '').upper(), status='PUBLISHED').first()
    finally:
        reset_current_school_id(token)
    if not card:
        raise Http404
    token = set_current_school_id(card.school_id)
    try:
        pdf = services.render_pdf(card, card.school, _verify_url(request, card))
    finally:
        reset_current_school_id(token)
    response = HttpResponse(pdf, content_type='application/pdf')
    name = f'report-card-{card.student.admission_number}-{card.term.name}'.replace('/', '-').replace(' ', '_')
    response['Content-Disposition'] = f'inline; filename="{name}.pdf"'
    response['X-Robots-Tag'] = 'noindex'
    return response


# ---------------------------------------------------------------- family portal
def _portal_students(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        return guardian.students.all()
    return Student.objects.filter(user=request.user)


@permission_required('portal.view')
def portal_report_cards(request):
    students = _portal_students(request)
    cards = ReportCard.objects.filter(student__in=students, status='PUBLISHED').select_related('student', 'term__academic_year').order_by('-term__start_date')
    return render(request, 'academics/portal_report_cards.html', {'cards': cards})


@permission_required('portal.view')
def portal_report_card_pdf(request, pk):
    card = get_object_or_404(ReportCard.objects.select_related('student', 'term__academic_year', 'class_level', 'stream'),
                             pk=pk, status='PUBLISHED', student__in=_portal_students(request))
    return _pdf_response(request, card)
