"""E-learning: live classes (Jitsi links created for you, or paste Zoom / Meet / Teams) and learning materials, for staff and the family portal."""
import mimetypes
from datetime import timedelta

from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import Guardian, Student
from school.simple_page import badge, link, page, post_button, style
from .forms import LiveClassForm, MaterialForm
from .models import LearningMaterial, LiveClass

NAV = [('live_classes', 'Live classes'), ('materials', 'Learning materials')]


def _csrf(request):
    from django.middleware.csrf import get_token
    return get_token(request)


def _join(c):
    return format_html('<a class="btn btn-sm btn-primary" href="{}" target="_blank" rel="noopener">Join</a>', c.join_url)


def _state(c):
    now = timezone.now()
    if c.is_live:
        return badge('Live now', 'bad')
    return badge('Upcoming', 'info') if c.starts_at > now else badge('Ended', 'muted')


@permission_required('elearning.view')
def live_classes(request):
    can = request_has_permission(request, 'elearning.manage')
    form = style(LiveClassForm(request.POST or None)) if can else None
    if request.method == 'POST' and can and form.is_valid():
        c = form.save(commit=False)
        c.teacher = request.user
        c.save()
        messages.success(request, f'Live class scheduled. Learners and parents will see the Join button in their portal. {"Link: " + c.join_url if c.provider == "JITSI" else ""}')
        return redirect('live_classes')
    csrf = _csrf(request)
    since = timezone.now() - timedelta(days=3)
    rows = [[c.title, f'{c.class_level.name}{" · " + c.stream.name if c.stream else ""}', c.subject.name if c.subject else '—', f'{timezone.localtime(c.starts_at):%a %d %b, %H:%M}', f'{c.duration_minutes} min',
             c.get_provider_display().split(' (')[0], _state(c),
             format_html('{} {}', _join(c), post_button(reverse('live_delete', args=[c.pk]), 'Delete', csrf, 'btn btn-sm btn-outline-danger', confirm='Delete this live class?') if can else '')]
            for c in LiveClass.objects.filter(starts_at__gte=since).select_related('class_level', 'stream', 'subject')]
    return page(request, kicker='E-learning', title='Live classes', intro='Schedule an online lesson. Choose Jitsi and a free meeting room is created for you, or paste a Zoom, Google Meet or Teams link.', nav=NAV, active='live_classes',
                table={'headers': ['Lesson', 'Class', 'Subject', 'When', 'Length', 'Service', '', ''], 'rows': rows, 'empty': 'No live classes scheduled.'}, form=form, form_title='Schedule a live class', form_submit='Schedule')


@permission_required('elearning.manage')
def live_delete(request, pk):
    if request.method == 'POST':
        get_object_or_404(LiveClass, pk=pk).delete()
        messages.success(request, 'Live class deleted.')
    return redirect('live_classes')


@permission_required('elearning.view')
def materials(request):
    can = request_has_permission(request, 'elearning.manage')
    form = style(MaterialForm(request.POST or None, request.FILES or None)) if can else None
    if request.method == 'POST' and can and form.is_valid():
        m = form.save(commit=False)
        m.posted_by = request.user
        m.save()
        messages.success(request, 'Learning material posted for the class.')
        return redirect('materials')
    csrf = _csrf(request)
    rows = [[m.title, m.get_kind_display().split(' (')[0], m.class_level.name, m.subject.name if m.subject else '—', _open_link(m), m.posted_by.get_username() if m.posted_by else '—',
             post_button(reverse('material_delete', args=[m.pk]), 'Delete', csrf, 'btn btn-sm btn-outline-danger', confirm='Delete this material?') if can else ''] for m in LearningMaterial.objects.select_related('class_level', 'subject', 'posted_by')[:200]]
    return page(request, kicker='E-learning', title='Learning materials', intro='Post videos, notes, documents and links for a class. Learners and parents see them in their portal.', nav=NAV, active='materials',
                table={'headers': ['Title', 'Type', 'Class', 'Subject', 'Open', 'Posted by', ''], 'rows': rows, 'empty': 'No materials yet.'}, form=form, form_title='Post material', form_submit='Post', multipart=True)


def _open_link(m):
    if m.kind in ('VIDEO', 'LINK'):
        return format_html('<a href="{}" target="_blank" rel="noopener">Open link</a>', m.url)
    if m.kind == 'DOCUMENT' and m.file:
        return link(reverse('material_file', args=[m.pk]), 'Download')
    return link(reverse('material_view', args=[m.pk]), 'Read')


@permission_required('elearning.manage')
def material_delete(request, pk):
    if request.method == 'POST':
        m = get_object_or_404(LearningMaterial, pk=pk)
        if m.file:
            m.file.delete(save=False)
        m.delete()
        messages.success(request, 'Material deleted.')
    return redirect('materials')


def _my_students(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        return list(guardian.students.filter(status='ACTIVE').select_related('class_level', 'stream'))
    return list(Student.objects.filter(user=request.user, status='ACTIVE').select_related('class_level', 'stream'))


def _can_see(request, material):
    if request_has_permission(request, 'elearning.view'):
        return True
    return any(s.class_level_id == material.class_level_id for s in _my_students(request))


def material_file(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    m = get_object_or_404(LearningMaterial, pk=pk, published=True)
    if not m.file or not _can_see(request, m):
        raise Http404
    resp = FileResponse(m.file.open('rb'), as_attachment=True, filename=m.file.name.rsplit('/', 1)[-1].split('_', 1)[-1])
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, no-store'
    return resp


def material_view(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    m = get_object_or_404(LearningMaterial, pk=pk, published=True)
    if not _can_see(request, m):
        raise Http404
    return page(request, kicker='Learning material', title=m.title, intro=f'{m.class_level.name} · {m.subject.name if m.subject else "All subjects"}',
                extra_html=format_html('<div class="es-card es-card-body" style="white-space:pre-wrap">{}</div>', m.notes or 'No notes.'))


@permission_required('portal.view')
def portal_elearning(request):
    kids = _my_students(request)
    now = timezone.now()
    live_rows, mat_rows = [], []
    seen_m = set()
    for s in kids:
        for c in LiveClass.objects.filter(class_level=s.class_level, starts_at__gte=now - timedelta(hours=3), starts_at__lte=now + timedelta(days=14)).select_related('subject', 'stream'):
            if c.stream_id and c.stream_id != s.stream_id:
                continue
            live_rows.append([s.first_name, c.title, c.subject.name if c.subject else '—', f'{timezone.localtime(c.starts_at):%a %d %b, %H:%M}', f'{c.duration_minutes} min', _state(c), _join(c) if (c.is_live or c.starts_at > now) else ''])
        for m in LearningMaterial.objects.filter(class_level=s.class_level, published=True).select_related('subject')[:40]:
            if m.pk in seen_m:
                continue
            seen_m.add(m.pk)
            mat_rows.append([s.class_level.name, m.title, m.subject.name if m.subject else '—', m.get_kind_display().split(' (')[0], _open_link(m), f'{m.created_at:%d %b}'])
    live_rows.sort(key=lambda r: r[3])
    return page(request, kicker='Learning', title='E-learning', intro='Join online lessons and open the notes, videos and documents your teachers post.',
                tables=[{'title': 'Live classes', 'headers': ['Learner', 'Lesson', 'Subject', 'When', 'Length', '', ''], 'rows': live_rows, 'empty': 'No live classes in the next two weeks.'},
                        {'title': 'Learning materials', 'headers': ['Class', 'Title', 'Subject', 'Type', 'Open', 'Posted'], 'rows': mat_rows, 'empty': 'No materials posted yet.'}])
