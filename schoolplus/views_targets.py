"""Set exam targets and compare them with results."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import ClassLevel, Examination, Stream, Subject, Term
from school.simple_page import link, page
from . import targets as T
from .charts import chart
from .models import ExamTarget


def _csrf(request):
    from django.middleware.csrf import get_token
    return get_token(request)


@permission_required('targets.manage')
def targets_home(request):
    terms = list(Term.objects.select_related('academic_year').order_by('-start_date'))
    classes = list(ClassLevel.objects.order_by('name'))
    g = request.POST if request.method == 'POST' else request.GET
    term = next((t for t in terms if str(t.pk) == g.get('term')), None) or next((t for t in terms if t.is_current), terms[0] if terms else None)
    cl = next((c for c in classes if str(c.pk) == g.get('class')), None) or (classes[0] if classes else None)
    if not term or not cl:
        return page(request, kicker='Analytics', title='Exam targets', intro='Add an academic year, term and classes first.')
    streams = list(Stream.objects.filter(class_level=cl).order_by('name'))
    subjects = list(cl.subjects.order_by('name'))
    existing = {(t.stream_id, t.subject_id): t for t in ExamTarget.objects.filter(term=term, class_level=cl)}
    if request.method == 'POST':
        saved = removed = 0
        for sid in [None] + [s.pk for s in streams]:
            for sub in subjects:
                raw = (request.POST.get(f't_{sid or 0}_{sub.pk}') or '').strip()
                cur = existing.get((sid, sub.pk))
                if not raw:
                    if cur:
                        cur.delete()
                        removed += 1
                    continue
                try:
                    val = Decimal(raw)
                except InvalidOperation:
                    messages.error(request, f'"{raw}" is not a number.')
                    return redirect(f"{request.path}?term={term.pk}&class={cl.pk}")
                if not 0 <= val <= 100:
                    messages.error(request, 'A target is a percentage between 0 and 100.')
                    return redirect(f"{request.path}?term={term.pk}&class={cl.pk}")
                if cur:
                    if cur.target_percent != val:
                        cur.target_percent = val
                        cur.save(update_fields=['target_percent', 'updated_at'])
                        saved += 1
                else:
                    ExamTarget.objects.create(term=term, class_level=cl, stream_id=sid, subject=sub, target_percent=val)
                    saved += 1
        messages.success(request, f'Targets saved ({saved} set or changed, {removed} cleared).')
        return redirect(f"{request.path}?term={term.pk}&class={cl.pk}")
    opt = lambda items, cur, lab: ''.join(format_html('<option value="{}" {}>{}</option>', i.pk, 'selected' if cur and cur.pk == i.pk else '', lab(i)) for i in items)
    picker = format_html('<form method="get" class="row g-2 mb-3"><div class="col-md-4"><select class="form-select" name="term">{}</select></div><div class="col-md-3"><select class="form-select" name="class">{}</select></div>'
                         '<div class="col-auto"><button class="btn btn-soft">Show</button></div></form>', mark_safe(opt(terms, term, lambda t: f'{t.name} · {t.academic_year}')), mark_safe(opt(classes, cl, str)))
    if not subjects:
        return page(request, kicker='Analytics', title='Exam targets', intro='This class has no subjects yet. Assign subjects to the class first.', extra_html=picker)
    head = ''.join(format_html('<th style="min-width:92px">{}</th>', s.name) for s in subjects)
    body = ''
    for sid, label in [(None, 'All streams (default)')] + [(s.pk, s.name) for s in streams]:
        cells = ''.join(format_html('<td><input class="form-control form-control-sm" name="t_{}_{}" value="{}" inputmode="decimal" placeholder="—"></td>', sid or 0, s.pk,
                                    f'{existing[(sid, s.pk)].target_percent:g}' if (sid, s.pk) in existing else '') for s in subjects)
        body += format_html('<tr><th class="text-nowrap">{}</th>{}</tr>', label, mark_safe(cells))
    form = format_html('<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><input type="hidden" name="term" value="{}"><input type="hidden" name="class" value="{}">'
                       '<p class="small text-muted">Type the target mean score (percent) for each subject. The "All streams" row applies to any stream that has no target of its own. Leave a box empty for no target.</p>'
                       '<div class="table-responsive"><table class="table table-sm align-middle"><thead><tr><th>Stream</th>{}</tr></thead><tbody>{}</tbody></table></div>'
                       '<button class="btn btn-primary">Save targets</button></form>', _csrf(request), term.pk, cl.pk, mark_safe(head), mark_safe(body))
    return page(request, kicker='Analytics', title='Exam targets', intro='Set a target mean score for each subject and stream, then see how results compare.', extra_html=picker, after_html=form,
                actions=[(reverse('targets_compare'), 'Targets vs results')])


def _tone(gap):
    return '#15803d' if gap >= 0 else ('#b45309' if gap >= -5 else '#dc2626')


@permission_required('analytics.view')
def targets_compare(request):
    exams = list(Examination.objects.select_related('class_level', 'term').order_by('-date', '-pk')[:80])
    exam = next((e for e in exams if str(e.pk) == request.GET.get('exam')), None) or (exams[0] if exams else None)
    if not exam:
        return page(request, kicker='Analytics', title='Targets vs results', intro='No exams yet.')
    cells, overall, ids = T.actual_means(exam)
    get, has = T.target_lookup(exam)
    streams = sorted({k[0] for k in cells})
    stream = request.GET.get('stream') if request.GET.get('stream') in streams else ''
    pick = lambda e: format_html('<option value="{}" {}>{} · {} · {}</option>', e.pk, 'selected' if e.pk == exam.pk else '', e.name, e.class_level.name, e.term.name)
    sopt = format_html('<option value="">All streams together</option>') + mark_safe(''.join(format_html('<option value="{}" {}>{}</option>', s, 'selected' if s == stream else '', s) for s in streams))
    picker = format_html('<form method="get" class="d-flex flex-wrap gap-2 mb-3"><select class="form-select" style="max-width:420px" name="exam">{}</select><select class="form-select" style="max-width:220px" name="stream">{}</select><button class="btn btn-soft">Show</button></form>',
                         mark_safe(''.join(pick(e) for e in exams)), sopt)
    actions = [(reverse('analytics_heatmap') + f'?exam={exam.pk}', 'Heatmap')] + ([(reverse('targets_home') + f'?term={exam.term_id}&class={exam.class_level_id}', 'Edit targets')] if request_has_permission(request, 'targets.manage') else [])
    if not has:
        return page(request, kicker='Analytics', title='Targets vs results', intro=f'No targets are set for {exam.class_level.name} in {exam.term.name} yet.', extra_html=picker, actions=actions)
    rows, labels, tvals, avals = [], [], [], []
    for sub in sorted(overall):
        sid = ids[sub]
        actual = (cells.get((stream, sub)) if stream else overall[sub])
        tgt = get(ids.get(('stream', stream)) if stream else None, sid)
        if actual is None:
            continue
        labels.append(sub)
        tvals.append(tgt)
        avals.append(actual)
        if tgt is None:
            rows.append([sub, '—', f'{actual:.1f}%', '—', '—'])
        else:
            gap = actual - tgt
            rows.append([sub, f'{tgt:g}%', f'{actual:.1f}%', format_html('<b style="color:{}">{}</b>', _tone(gap), f'{gap:+.1f}'), 'Target met' if gap >= 0 else 'Below target'])
    set_pairs = [(t, a) for t, a in zip(tvals, avals) if t is not None]
    met = sum(1 for t, a in set_pairs if a >= t)
    mt = sum(t for t, _ in set_pairs) / len(set_pairs) if set_pairs else None
    ma = sum(a for _, a in set_pairs) / len(set_pairs) if set_pairs else None
    kpis = [('Subjects with a target', len(set_pairs)), ('Target met', f'{met} / {len(set_pairs)}', '#15803d' if set_pairs and met == len(set_pairs) else '#b45309'),
            ('Mean target', f'{mt:.1f}%' if mt is not None else '—'), ('Mean actual', f'{ma:.1f}%' if ma is not None else '—', _tone(ma - mt) if mt is not None else None)]
    g = chart(labels, [('Target', tvals, '#94a3b8'), ('Actual', avals, '#0f766e')], fixed_max=100, unit='%', fmt='{:.0f}')
    # per stream summary
    srows = []
    for st in streams:
        ts, as_ = [], []
        for sub in overall:
            a = cells.get((st, sub))
            t = get(ids.get(('stream', st)), ids[sub])
            if a is not None and t is not None:
                ts.append(t)
                as_.append(a)
        if ts:
            gap = sum(as_) / len(as_) - sum(ts) / len(ts)
            srows.append([st, f'{sum(ts) / len(ts):.1f}%', f'{sum(as_) / len(as_):.1f}%', format_html('<b style="color:{}">{}</b>', _tone(gap), f'{gap:+.1f}'), f'{sum(1 for t, a in zip(ts, as_) if a >= t)} / {len(ts)}'])
    return page(request, kicker='Analytics', title='Targets vs results', intro=f'{exam.name} · {exam.class_level.name} · {exam.term.name}' + (f' · stream {stream}' if stream else ' · all streams together'),
                kpis=kpis, extra_html=picker, after_html=g, actions=actions,
                tables=[{'title': 'Subjects', 'headers': ['Subject', 'Target', 'Actual', 'Gap (points)', ''], 'rows': rows, 'empty': 'No marks for this exam yet.'},
                        {'title': 'Streams', 'headers': ['Stream', 'Mean target', 'Mean actual', 'Gap (points)', 'Subjects on target'], 'rows': srows, 'empty': 'No stream has both a target and marks.'}])
