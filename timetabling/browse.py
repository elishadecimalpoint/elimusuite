"""Timetables menu: pick the master, a class, a teacher or the summary from one page."""
from collections import defaultdict

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html

from school.access_control import permission_required, request_has_permission
from school.models import StaffMember, Lesson
from school.simple_page import page
from .models import Timetable, Placement
from .views import _streams

TYPES = [('master', 'Master timetable (whole school)'), ('class', 'Class timetable'), ('teacher', 'Teacher timetable'), ('summary', 'Summary (lessons per teacher and class)')]


def _visible(request):
    qs = Timetable.objects.order_by('-status', '-created_at')
    if not request_has_permission(request, 'timetable.manage'):
        qs = qs.filter(status='PUBLISHED')
    return list(qs)


@permission_required('timetable.view')
def tt_browse(request):
    timetables = _visible(request)
    chosen = next((t for t in timetables if str(t.pk) == request.GET.get('tt', '')), None) or \
        next((t for t in timetables if t.status == 'PUBLISHED'), None) or (timetables[0] if timetables else None)
    kind = request.GET.get('type', '')
    oid = request.GET.get('id', '')
    if chosen and kind in dict(TYPES) and request.GET.get('go'):
        if kind == 'master':
            return redirect(f"{reverse('tt_summary', args=[chosen.pk])}?mode=classes")
        if kind == 'summary':
            return redirect('tt_load', pk=chosen.pk)
        url = f"{reverse('tt_view', args=[chosen.pk])}?kind={kind}"
        return redirect(f'{url}&id={oid}' if oid.isdigit() else url)
    teachers = list(StaffMember.objects.filter(lesson_cards__timetable=chosen).distinct().order_by('full_name')) if chosen else []
    return render(request, 'timetabling/browse.html', {
        'timetables': timetables, 'chosen': chosen, 'types': TYPES, 'kind': kind or 'master', 'oid': oid,
        'streams': _streams(), 'teachers': teachers, 'can_manage': request_has_permission(request, 'timetable.manage'),
        'manual_lessons': Lesson.objects.exists(),
    })


@permission_required('timetable.view')
def tt_load(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    if tt.status != 'PUBLISHED' and not request_has_permission(request, 'timetable.manage'):
        messages.info(request, 'That timetable is not published yet.')
        return redirect('tt_browse')
    teacher = defaultdict(lambda: {'n': 0, 'classes': set(), 'subjects': set(), 'days': defaultdict(int)})
    klass = defaultdict(lambda: defaultdict(int))
    names = {}
    for pl in Placement.objects.filter(timetable=tt).select_related('card__teacher', 'card__subject').prefetch_related('card__streams__class_level'):
        t = teacher[pl.card.teacher]
        t['n'] += 1
        t['subjects'].add(pl.card.subject.name)
        t['days'][pl.day] += 1
        for s in pl.card.streams.all():
            t['classes'].add(str(s))
            klass[s.pk][pl.card.subject.name] += 1
            names[s.pk] = s
    two = tt.weeks == 2
    t_rows = [[st.full_name, v['n']] + ([round(v['n'] / 2, 1)] if two else []) + [max(v['days'].values()) if v['days'] else 0,
               ', '.join(sorted(v['subjects'])), ', '.join(sorted(v['classes']))]
              for st, v in sorted(teacher.items(), key=lambda kv: (-kv[1]['n'], kv[0].full_name))]
    c_rows = []
    for s in _streams():
        if s.pk in klass:
            subj = klass[s.pk]
            c_rows.append([str(s), sum(subj.values()), ', '.join(f'{k} {v}' for k, v in sorted(subj.items()))])
    total = sum(r[1] for r in t_rows)
    nav = [('tt_browse', 'All timetables')]
    actions = [(f"{reverse('tt_summary', args=[tt.pk])}?mode=classes", 'Master timetable', 'btn btn-soft btn-sm')]
    return page(request, kicker=tt.name + ('' if tt.status == 'PUBLISHED' else ' (draft)'), title='Timetable summary', nav=nav, active='',
                intro='How many lessons each teacher and class has in the cycle. "Busiest day" is the most lessons the teacher has on one day.',
                kpis=[('Teachers', len(t_rows)), ('Classes', len(c_rows)), ('Lessons placed', total),
                      ('Average per teacher', round(total / len(t_rows), 1) if t_rows else 0)],
                actions=actions,
                tables=[{'title': 'Teachers', 'headers': ['Teacher', 'Lessons in cycle'] + (['Per week'] if two else []) + ['Busiest day', 'Subjects', 'Classes'],
                         'rows': t_rows, 'numeric': {1, 2, 3} if two else {1, 2}, 'empty': 'No lessons placed yet.'},
                        {'title': 'Classes', 'headers': ['Class', 'Lessons in cycle', 'By learning area'], 'rows': c_rows, 'numeric': {1},
                         'empty': 'No lessons placed yet.'}])
