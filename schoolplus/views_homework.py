"""Homework: teachers set it with a due date, learners (or parents for them) hand in text or a file, teachers mark and give feedback."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import Student
from school.simple_page import badge, link, page, post_button, style
from .forms import HomeworkForm, SubmissionForm
from .models import Homework, HomeworkSubmission
from .views_elearning import _my_students


def _csrf(request):
    from django.middleware.csrf import get_token
    return get_token(request)


def _file_response(f):
    try:
        fh = f.open('rb')
    except (FileNotFoundError, ValueError):
        raise Http404
    resp = FileResponse(fh, as_attachment=True, filename=f.name.rsplit('/', 1)[-1].split('_', 1)[-1])
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, no-store'
    return resp


# ------------------------------------------------------------------ staff
@permission_required('homework.manage')
def homework_list(request):
    form = style(HomeworkForm(request.POST or None, request.FILES or None))
    if request.method == 'POST' and form.is_valid():
        h = form.save(commit=False)
        h.teacher = request.user
        h.save()
        messages.success(request, 'Homework set. Learners and parents can see it in their portal.')
        return redirect('homework_detail', pk=h.pk)
    now = timezone.now()
    rows = []
    for h in Homework.objects.select_related('class_level', 'stream', 'subject').annotate(n_sub=Count('submissions'), n_late=Count('submissions', filter=Q(submissions__late=True)),
                                                                                       n_marked=Count('submissions', filter=Q(submissions__marked_at__isnull=False)))[:200]:
        expected = h.learners().count()
        rows.append([link(reverse('homework_detail', args=[h.pk]), h.title), f'{h.class_level.name}{" · " + h.stream.name if h.stream else ""}', h.subject.name if h.subject else '—',
                     f'{timezone.localtime(h.due_at):%a %d %b, %H:%M}', f'{h.n_sub} / {expected}', h.n_late or '', f'{h.n_marked} / {h.n_sub}',
                     badge('Open', 'info') if h.due_at > now else badge('Closed', 'muted')])
    return page(request, kicker='Teaching', title='Homework', intro='Set homework for a class, see who has handed in, mark it and give feedback. Late work is flagged automatically.',
                table={'headers': ['Homework', 'Class', 'Subject', 'Due', 'Handed in', 'Late', 'Marked', ''], 'rows': rows, 'empty': 'No homework yet. Set the first one on the right.'},
                form=form, form_title='Set homework', form_submit='Set homework', multipart=True)


@permission_required('homework.manage')
def homework_detail(request, pk):
    h = get_object_or_404(Homework.objects.select_related('class_level', 'stream', 'subject'), pk=pk)
    learners = list(h.learners().order_by('last_name', 'first_name'))
    subs = {s.student_id: s for s in h.submissions.select_related('submitted_by')}
    if request.method == 'POST':
        saved = 0
        for st in learners:
            sub = subs.get(st.pk)
            if not sub:
                continue
            raw = (request.POST.get(f'score_{st.pk}') or '').strip()
            fb = (request.POST.get(f'fb_{st.pk}') or '').strip()[:500]
            try:
                score = Decimal(raw) if raw else None
            except InvalidOperation:
                messages.error(request, f'"{raw}" is not a number for {st.full_name}.')
                return redirect('homework_detail', pk=h.pk)
            if score is not None and not (0 <= score <= h.max_score):
                messages.error(request, f'{st.full_name}: the mark must be between 0 and {h.max_score}.')
                return redirect('homework_detail', pk=h.pk)
            if score != sub.score or fb != sub.feedback:
                sub.score, sub.feedback = score, fb
                sub.marked_by, sub.marked_at = request.user, (timezone.now() if (score is not None or fb) else None)
                sub.save(update_fields=['score', 'feedback', 'marked_by', 'marked_at', 'updated_at'])
                saved += 1
        messages.success(request, f'Marks and feedback saved for {saved} learner(s).')
        return redirect('homework_detail', pk=h.pk)
    body, handed, late = '', 0, 0
    for st in learners:
        sub = subs.get(st.pk)
        if sub:
            handed += 1
            late += 1 if sub.late else 0
            work = ''
            if sub.text:
                work += format_html('<div style="white-space:pre-wrap;max-width:420px">{}</div>', sub.text[:600] + ('…' if len(sub.text) > 600 else ''))
            if sub.file:
                work += format_html('<a href="{}">Download file</a>', reverse('homework_sub_file', args=[sub.pk]))
            status = badge('Late', 'bad') if sub.late else badge('On time', 'ok')
            when = f'{timezone.localtime(sub.submitted_at):%d %b %H:%M}'
            cells = format_html('<td>{}<br><span class="small text-muted">{}</span></td><td>{}</td><td><input class="form-control form-control-sm" style="width:80px" name="score_{}" value="{}" inputmode="decimal"> <span class="small text-muted">/ {}</span></td>'
                                '<td><input class="form-control form-control-sm" name="fb_{}" value="{}" maxlength="500"></td>', status, when, work, st.pk, sub.score if sub.score is not None else '', h.max_score, st.pk, sub.feedback)
        else:
            cells = format_html('<td>{}</td><td class="text-muted">Nothing handed in</td><td></td><td></td>', badge('Missing', 'warn') if h.due_at < timezone.now() else badge('Waiting', 'muted'))
        body += format_html('<tr><td class="text-nowrap">{}<br><span class="small text-muted">{}</span></td>{}</tr>', st.full_name, st.admission_number, cells)
    table = format_html('<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><div class="table-responsive"><table class="table align-middle">'
                        '<thead><tr><th>Learner</th><th>Status</th><th>Work</th><th>Mark</th><th>Feedback</th></tr></thead><tbody>{}</tbody></table></div>'
                        '<button class="btn btn-primary">Save marks and feedback</button></form>', _csrf(request), mark_safe(body))
    acts = [(reverse('homework_list'), 'All homework')]
    if h.attachment:
        acts.append((reverse('homework_attachment', args=[h.pk]), 'Worksheet'))
    side = post_button(reverse('homework_delete', args=[h.pk]), 'Delete this homework', _csrf(request), 'btn btn-outline-danger btn-sm', confirm='Delete this homework and everything handed in?')
    return page(request, kicker='Homework', title=h.title, intro=f'{h.class_level.name}{" · " + h.stream.name if h.stream else ""} · {h.subject.name if h.subject else "All subjects"} · due {timezone.localtime(h.due_at):%a %d %b %Y, %H:%M} · marked out of {h.max_score}',
                kpis=[('Handed in', f'{handed} / {len(learners)}'), ('Late', late, '#dc2626' if late else None), ('Missing', max(len(learners) - handed, 0), '#b45309')], actions=acts,
                extra_html=format_html('<div class="es-card es-card-body mb-3" style="white-space:pre-wrap">{}</div>', h.instructions or 'No instructions.'), after_html=table, side_html=side)


@permission_required('homework.manage')
def homework_delete(request, pk):
    h = get_object_or_404(Homework, pk=pk)
    if request.method == 'POST':
        for s in h.submissions.all():
            if s.file:
                s.file.delete(save=False)
        if h.attachment:
            h.attachment.delete(save=False)
        h.delete()
        messages.success(request, 'Homework deleted.')
    return redirect('homework_list')


def _may_see_submission(request, sub):
    if request_has_permission(request, 'homework.manage'):
        return True
    return any(s.pk == sub.student_id for s in _my_students(request))


def homework_sub_file(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    sub = get_object_or_404(HomeworkSubmission, pk=pk)
    if not sub.file or not _may_see_submission(request, sub):
        raise Http404
    return _file_response(sub.file)


def homework_attachment(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    h = get_object_or_404(Homework, pk=pk)
    ok = request_has_permission(request, 'homework.manage') or (h.published and any(s.class_level_id == h.class_level_id for s in _my_students(request)))
    if not h.attachment or not ok:
        raise Http404
    return _file_response(h.attachment)


# ------------------------------------------------------------------ learners and parents
@permission_required('portal.view')
def portal_homework(request):
    kids = _my_students(request)
    now = timezone.now()
    rows = []
    for s in kids:
        for h in Homework.objects.filter(class_level=s.class_level, published=True, due_at__gte=now - timezone.timedelta(days=45)).select_related('subject', 'stream'):
            if h.stream_id and h.stream_id != s.stream_id:
                continue
            sub = HomeworkSubmission.objects.filter(homework=h, student=s).first()
            if sub and sub.marked:
                status = badge(f'Marked: {float(sub.score):g} / {h.max_score}' if sub.score is not None else 'Marked', 'ok')
            elif sub:
                status = badge('Handed in late', 'bad') if sub.late else badge('Handed in', 'info')
            else:
                status = badge('Overdue', 'bad') if h.due_at < now else badge('To do', 'warn')
            rows.append([h.due_at, s.first_name, h.subject.name if h.subject else '—', h.title, f'{timezone.localtime(h.due_at):%a %d %b, %H:%M}', status,
                         link(reverse('portal_homework_submit', args=[h.pk, s.pk]), 'View' if sub and sub.marked else ('Change' if sub else 'Hand in'))])
    rows.sort(key=lambda r: r[0], reverse=True)
    return page(request, kicker='Learning', title='Homework', intro='See homework set by teachers, hand it in on time and read your teacher\'s feedback.',
                table={'headers': ['Learner', 'Subject', 'Homework', 'Due', 'Status', ''], 'rows': [r[1:] for r in rows], 'empty': 'No homework at the moment.'})


@permission_required('portal.view')
def portal_homework_submit(request, pk, student_pk):
    student = next((s for s in _my_students(request) if s.pk == student_pk), None)
    h = get_object_or_404(Homework, pk=pk, published=True)
    if not student or student.class_level_id != h.class_level_id or (h.stream_id and h.stream_id != student.stream_id):
        raise Http404
    sub = HomeworkSubmission.objects.filter(homework=h, student=student).first()
    locked = bool(sub and sub.marked)
    form = None if locked else style(SubmissionForm(request.POST or None, request.FILES or None, homework=h))
    if request.method == 'POST' and not locked and form.is_valid():
        now = timezone.now()
        sub = sub or HomeworkSubmission(homework=h, student=student)
        if 'text' in form.cleaned_data:
            sub.text = form.cleaned_data['text']
        if form.cleaned_data.get('file'):
            if sub.file:
                sub.file.delete(save=False)
            sub.file = form.cleaned_data['file']
        sub.submitted_by, sub.submitted_at, sub.late = request.user, now, now > h.due_at
        sub.save()
        messages.success(request, 'Handed in late. Your teacher will see the time.' if sub.late else 'Homework handed in on time. Well done!')
        return redirect('portal_homework')
    info = []
    if h.instructions:
        info.append(format_html('<div class="es-card es-card-body mb-3" style="white-space:pre-wrap">{}</div>', h.instructions))
    if h.attachment:
        info.append(format_html('<p><a class="btn btn-soft btn-sm" href="{}">Download the worksheet</a></p>', reverse('homework_attachment', args=[h.pk])))
    if sub:
        done = format_html('<div class="es-card es-card-body mb-3"><b>You handed this in</b> on {} {}.{}{}{}</div>', f'{timezone.localtime(sub.submitted_at):%d %b %Y, %H:%M}', badge('late', 'bad') if sub.late else badge('on time', 'ok'),
                           format_html(' <a href="{}">Your file</a>.', reverse('homework_sub_file', args=[sub.pk])) if sub.file else '',
                           format_html('<br><b>Mark:</b> {} / {}', f'{float(sub.score):g}', h.max_score) if sub.score is not None else '',
                           format_html('<br><b>Teacher\'s feedback:</b> {}', sub.feedback) if sub.feedback else '')
        info.append(done)
    return page(request, kicker='Homework', title=h.title, intro=f'{student.first_name} · {h.subject.name if h.subject else h.class_level.name} · due {timezone.localtime(h.due_at):%a %d %b %Y, %H:%M}',
                extra_html=mark_safe(''.join(info)), form=form, form_title='Hand in your work' if not sub else 'Change what you handed in', form_submit='Hand in', multipart=True,
                actions=[(reverse('portal_homework'), 'Back to homework')])
