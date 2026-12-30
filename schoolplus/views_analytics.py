"""Subject x stream heatmap and the Ask page."""
from collections import defaultdict

from django.shortcuts import render
from django.utils.html import escape
from django.utils.safestring import mark_safe

from django.urls import reverse

from school.access_control import permission_required, request_has_permission
from school.models import Examination, Mark
from school.simple_page import page
from . import ask as ask_engine, charts, targets


def _colour(p):
    t = max(0.0, min(1.0, (float(p) - 35) / 40))
    return f'hsl({int(t * 120)},65%,{86 - int(t * 6)}%)'


def _gap_colour(gap):
    return 'hsl(120,55%,80%)' if gap >= 0 else ('hsl(45,85%,82%)' if gap >= -5 else 'hsl(0,70%,85%)')


@permission_required('analytics.view')
def heatmap(request):
    exams = list(Examination.objects.select_related('class_level', 'term').order_by('-date', '-pk')[:80])
    exam = next((e for e in exams if str(e.pk) == request.GET.get('exam')), None) or (exams[0] if exams else None)
    if not exam:
        return page(request, kicker='Analytics', title='Subject × stream heatmap', intro='No exams yet.')
    cells = defaultdict(list)
    subjects, streams = {}, {}
    for m in Mark.objects.filter(examination=exam).exclude(status__in=('X', 'Y')).select_related('student__stream', 'subject'):
        st = m.student.stream.name if m.student.stream else 'No stream'
        cells[(st, m.subject.name)].append(float(m.score) * 100 / exam.maximum_marks)
        subjects[m.subject.name] = m.subject_id
        streams[st] = m.student.stream_id
    get, has = targets.target_lookup(exam)
    gap_mode = has and request.GET.get('mode') == 'gap'
    picker = mark_safe('<form method="get" class="d-flex flex-wrap gap-2 mb-3"><select class="form-select" style="max-width:420px" name="exam">' + ''.join(
        f'<option value="{e.pk}" {"selected" if e.pk == exam.pk else ""}>{escape(e.name)} · {escape(e.class_level.name)} · {escape(e.term.name)}</option>' for e in exams) + '</select>'
        + ('<select class="form-select" style="max-width:200px" name="mode"><option value="">Mean score</option><option value="gap"' + (' selected' if gap_mode else '') + '>Gap to target</option></select>' if has else '')
        + '<button class="btn btn-soft">Show</button></form>')
    subs, sts = sorted(subjects), sorted(streams)
    mean = lambda v: sum(v) / len(v)
    head = ''.join(f'<th style="writing-mode:vertical-rl;transform:rotate(180deg);height:120px">{escape(x)}</th>' for x in subs)
    body = ''
    for st in sts:
        row = [mean(cells[(st, x)]) for x in subs if cells.get((st, x))]
        if not row:
            continue
        tds = ''
        for x in subs:
            v = cells.get((st, x))
            if not v:
                tds += '<td class="text-muted text-center">–</td>'
                continue
            val = mean(v)
            tgt = get(streams[st], subjects[x]) if has else None
            if gap_mode and tgt is not None:
                gap = val - tgt
                tds += f'<td style="background:{_gap_colour(gap)};text-align:center" title="{escape(x)}: {val:.1f}% against a target of {tgt:g}%">{val:.0f}<br><small>{gap:+.0f}</small></td>'
            elif gap_mode:
                tds += f'<td style="background:#f1f5f9;text-align:center" title="No target set">{val:.0f}</td>'
            else:
                tds += f'<td style="background:{_colour(val)};text-align:center"' + (f' title="Target {tgt:g}%"' if tgt is not None else '') + f'>{val:.0f}</td>'
        body += f'<tr><th class="text-nowrap">{escape(st)}</th>{tds}<td class="text-center fw-bold">{mean(row):.1f}</td></tr>'
    allv = {x: [p for st in sts for p in cells.get((st, x), [])] for x in subs}
    foot = '<tr><th>All streams</th>' + ''.join(f'<td class="text-center fw-bold">{mean(allv[x]):.0f}</td>' if allv[x] else '<td class="text-center">–</td>' for x in subs) + '<td></td></tr>'
    weak = []
    for st in sts:
        scored = sorted((mean(cells[(st, x)]), x) for x in subs if cells.get((st, x)))
        if scored:
            weak.append(f'<li><b>{escape(st)}</b>: {", ".join(f"{escape(x)} ({v:.0f}%)" for v, x in scored[:2])}</li>')
    if gap_mode:
        legend = '<div class="small text-muted mb-2">Each cell shows the mean score and, underneath, the gap to the target in points. <span style="background:hsl(120,55%,80%);padding:0 6px">on or above target</span> <span style="background:hsl(45,85%,82%);padding:0 6px">up to 5 below</span> <span style="background:hsl(0,70%,85%);padding:0 6px">more than 5 below</span></div>'
    else:
        legend = '<div class="d-flex align-items-center gap-2 small text-muted mb-2">Low <span style="display:inline-block;width:140px;height:12px;border-radius:6px;background:linear-gradient(90deg,hsl(0,65%,86%),hsl(60,65%,83%),hsl(120,65%,80%))"></span> High (mean score %)</div>'
    table = f'{legend}<div class="table-responsive"><table class="table table-sm table-bordered align-middle"><thead><tr><th>Stream</th>{head}<th>Mean</th></tr></thead><tbody>{body}{foot}</tbody></table></div>' if sts else '<p class="text-muted">No marks entered for this exam yet.</p>'
    graph = ''
    if sts:
        labs = [x for x in subs if allv[x]]
        tv = [get(None, subjects[x]) if has else None for x in labs]
        series = [('Mean score', [mean(allv[x]) for x in labs], '#0f766e')]
        if has and any(t is not None for t in tv):
            series.insert(0, ('Target', tv, '#94a3b8'))
        graph = charts.chart(labs, series, fixed_max=100, unit='%', fmt='{:.0f}')
    side = f'<div class="es-card es-card-body"><b>Weakest subjects per stream</b><ul class="mb-0 mt-2">{"".join(weak) or "<li>No marks yet.</li>"}</ul></div>' if weak else ''
    acts = [(reverse('targets_compare') + f'?exam={exam.pk}', 'Targets vs results')] if has else []
    if not has:
        acts = [(reverse('targets_home') + f'?term={exam.term_id}&class={exam.class_level_id}', 'Set targets')] if request_has_permission(request, 'targets.manage') else []
    return page(request, kicker='Analytics', title='Subject × stream heatmap', intro=f'Mean score per subject and stream for {exam.name}. ' + ('Targets are set for this class and term.' if has else 'Set targets to see the gap on this page.'),
                extra_html=picker, after_html=mark_safe(table + str(graph)), side_html=mark_safe(side), actions=acts)


@permission_required('dashboard.view')
def ask_page(request):
    q = (request.GET.get('q') or '').strip()[:200]
    result = ask_engine.answer(request, q) if q else None
    return render(request, 'schoolplus/ask.html', {'q': q, 'result': result, 'suggestions': ask_engine.SUGGESTIONS})
