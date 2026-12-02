"""Timetable pages: set-up (bell times, rooms, lessons, teacher limits), generate, view and adjust, print, publish."""
from collections import defaultdict
from datetime import time, datetime, date

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, Http404, HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_time

from school.access_control import permission_required, request_has_permission
from school.cbc import sort_key
from school.models import Stream, Subject, StaffMember, Term, AcademicYear, Lesson, Student, Guardian
from . import pdf as ttpdf
from .models import Timetable, TTPeriod, TTRoom, LessonCard, TeacherLimit, Placement, SubjectRule, DAY_NAMES, DAY_SHORT
from .solver import generate, check_cells

PRESETS = {
    'SECONDARY': ('Secondary / Junior: 9 × 40 min', [
        ('Lesson 1', '08:00', '08:40', 'LESSON'), ('Lesson 2', '08:40', '09:20', 'LESSON'), ('Short break', '09:20', '09:30', 'BREAK'),
        ('Lesson 3', '09:30', '10:10', 'LESSON'), ('Lesson 4', '10:10', '10:50', 'LESSON'), ('Tea break', '10:50', '11:20', 'BREAK'),
        ('Lesson 5', '11:20', '12:00', 'LESSON'), ('Lesson 6', '12:00', '12:40', 'LESSON'), ('Lunch', '12:40', '14:00', 'LUNCH'),
        ('Lesson 7', '14:00', '14:40', 'LESSON'), ('Lesson 8', '14:40', '15:20', 'LESSON'), ('Lesson 9', '15:20', '16:00', 'LESSON')]),
    'PRIMARY': ('Primary: 8 × 35 min', [
        ('Lesson 1', '08:00', '08:35', 'LESSON'), ('Lesson 2', '08:35', '09:10', 'LESSON'), ('Break', '09:10', '09:30', 'BREAK'),
        ('Lesson 3', '09:30', '10:05', 'LESSON'), ('Lesson 4', '10:05', '10:40', 'LESSON'), ('Tea break', '10:40', '11:10', 'BREAK'),
        ('Lesson 5', '11:10', '11:45', 'LESSON'), ('Lesson 6', '11:45', '12:20', 'LESSON'), ('Lunch', '12:20', '13:20', 'LUNCH'),
        ('Lesson 7', '13:20', '13:55', 'LESSON'), ('Lesson 8', '13:55', '14:30', 'LESSON')]),
    'PREPRIMARY': ('Pre-primary: 6 × 30 min', [
        ('Lesson 1', '08:00', '08:30', 'LESSON'), ('Lesson 2', '08:30', '09:00', 'LESSON'), ('Break', '09:00', '09:30', 'BREAK'),
        ('Lesson 3', '09:30', '10:00', 'LESSON'), ('Lesson 4', '10:00', '10:30', 'LESSON'), ('Snack', '10:30', '11:00', 'BREAK'),
        ('Lesson 5', '11:00', '11:30', 'LESSON'), ('Lesson 6', '11:30', '12:00', 'LESSON')]),
}
TABS = [('periods', 'Days & periods'), ('lessons', 'Lessons'), ('teachers', 'Teachers'), ('rules', 'Constraints'), ('rooms', 'Rooms'), ('generate', 'Generate')]


def _streams():
    return sorted(Stream.objects.select_related('class_level'), key=lambda s: (sort_key(s.class_level.name), s.name))


def _apply_preset(tt, key):
    tt.periods.all().delete()
    for i, (label, s, e, kind) in enumerate(PRESETS[key][1], start=1):
        TTPeriod.objects.create(timetable=tt, order=i, label=label, start=parse_time(s), end=parse_time(e), kind=kind)


# ------------------------------------------------------------------ list / create
@permission_required('timetable.view')
def tt_list(request):
    can_manage = request_has_permission(request, 'timetable.manage')
    if request.method == 'POST' and can_manage:
        name = (request.POST.get('name') or '').strip() or 'New timetable'
        days = [int(d) for d in request.POST.getlist('days') if d.isdigit() and 0 <= int(d) <= 6] or [0, 1, 2, 3, 4]
        term = Term.objects.filter(pk=request.POST.get('term') or 0).first()
        tt = Timetable.objects.create(name=name, term=term, academic_year=term.academic_year if term else None, days=days, created_by=request.user)
        source = Timetable.objects.filter(pk=request.POST.get('copy_from') or 0).first()
        if source:
            _copy(source, tt)
            messages.success(request, f'{tt.name} created as a copy of {source.name} (bell times, lessons and teacher limits).')
        else:
            _apply_preset(tt, request.POST.get('preset') if request.POST.get('preset') in PRESETS else 'SECONDARY')
            messages.success(request, f'{tt.name} created. Next: check the bell times, then add lessons.')
        return redirect('tt_setup', pk=tt.pk)
    tts = Timetable.objects.annotate(ncards=Count('cards', distinct=True)).select_related('term')
    return render(request, 'timetabling/list.html', {'timetables': tts, 'can_manage': can_manage, 'presets': [(k, v[0]) for k, v in PRESETS.items()],
                                                     'terms': Term.objects.select_related('academic_year').order_by('-start_date'),
                                                     'weekdays': list(enumerate(DAY_NAMES))})


def _copy(src, dst):
    for p in src.periods.all():
        TTPeriod.objects.create(timetable=dst, order=p.order, label=p.label, start=p.start, end=p.end, kind=p.kind)
    for c in src.cards.prefetch_related('streams'):
        n = LessonCard.objects.create(timetable=dst, subject=c.subject, teacher=c.teacher, per_week=c.per_week, doubles=c.doubles, room=c.room)
        n.streams.set(c.streams.all())
    for l in src.teacher_limits.all():
        TeacherLimit.objects.create(timetable=dst, teacher=l.teacher, unavailable=l.unavailable, max_per_day=l.max_per_day)


# ------------------------------------------------------------------ set-up
@permission_required('timetable.manage')
def tt_setup(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    tab = request.GET.get('tab') or request.POST.get('tab') or 'periods'
    action = request.POST.get('action')
    back = f"{request.path}?tab={tab}"
    if request.method == 'POST':
        with transaction.atomic():
            if action == 'preset' and request.POST.get('preset') in PRESETS:
                Placement.objects.filter(timetable=tt).delete()
                _apply_preset(tt, request.POST['preset'])
                messages.success(request, 'Bell times replaced. Generate the timetable again.')
            elif action == 'periods':
                for p in tt.periods.all():
                    if request.POST.get(f'del_{p.pk}'):
                        p.delete()
                        continue
                    s, e = parse_time(request.POST.get(f'start_{p.pk}') or ''), parse_time(request.POST.get(f'end_{p.pk}') or '')
                    if s and e and e > s:
                        p.label = (request.POST.get(f'label_{p.pk}') or p.label)[:30]
                        p.start, p.end = s, e
                        p.kind = request.POST.get(f'kind_{p.pk}') if request.POST.get(f'kind_{p.pk}') in dict(TTPeriod.KIND) else p.kind
                        p.save()
                    else:
                        messages.error(request, f'{p.label}: check the times.')
                s, e = parse_time(request.POST.get('new_start') or ''), parse_time(request.POST.get('new_end') or '')
                if s and e and e > s:
                    TTPeriod.objects.create(timetable=tt, order=(tt.periods.count() + 1), label=(request.POST.get('new_label') or 'Lesson')[:30],
                                            start=s, end=e, kind=request.POST.get('new_kind') if request.POST.get('new_kind') in dict(TTPeriod.KIND) else 'LESSON')
                for i, p in enumerate(sorted(tt.periods.all(), key=lambda x: x.start), start=1):
                    if p.order != i:
                        p.order = i
                        p.save(update_fields=['order', 'updated_at'])
                days = [int(d) for d in request.POST.getlist('days') if d.isdigit()]
                if days:
                    tt.days = sorted(set(d for d in days if d < 7))
                    tt.name = (request.POST.get('tt_name') or tt.name)[:120]
                    weeks = 2 if request.POST.get('weeks') == '2' else 1
                    if weeks != tt.weeks:
                        Placement.objects.filter(timetable=tt, day__gte=7).delete()
                        messages.info(request, 'Cycle changed. Generate again to fill ' + ('Week B.' if weeks == 2 else 'the single week.'))
                    tt.weeks = weeks
                    from django.utils.dateparse import parse_date as _pd
                    tt.cycle_start = _pd(request.POST.get('cycle_start') or '') or None
                    tt.save(update_fields=['days', 'name', 'weeks', 'cycle_start', 'updated_at'])
                messages.success(request, 'Bell times saved.')
            elif action == 'build':
                back = _build_bells(request, tt)
            elif action == 'limits':
                for f in ('teacher_max_per_day', 'teacher_min_per_day', 'class_max_per_day'):
                    v = request.POST.get(f) or ''
                    setattr(tt, f, int(v) if v.isdigit() and int(v) > 0 else None)
                if tt.teacher_max_per_day and tt.teacher_min_per_day and tt.teacher_min_per_day > tt.teacher_max_per_day:
                    messages.error(request, 'The minimum cannot be more than the maximum.')
                else:
                    tt.save(update_fields=['teacher_max_per_day', 'teacher_min_per_day', 'class_max_per_day', 'updated_at'])
                    messages.success(request, 'Daily limits saved. Generate again to apply them.')
            elif action == 'add_rule':
                a, b = Subject.objects.filter(pk=request.POST.get('subject_a') or 0).first(), Subject.objects.filter(pk=request.POST.get('subject_b') or 0).first()
                if a and b:
                    SubjectRule.objects.create(timetable=tt, subject_a=a, subject_b=b,
                                               rule=request.POST.get('rule') if request.POST.get('rule') in dict(SubjectRule.RULES) else 'NOT_CONSECUTIVE',
                                               break_separates=bool(request.POST.get('break_separates')),
                                               class_level_id=request.POST.get('class_level') or None)
                    messages.success(request, f'Rule added: {a.name} and {b.name}.')
                else:
                    messages.error(request, 'Choose both subjects.')
            elif action == 'delete_rule':
                SubjectRule.objects.filter(pk=request.POST.get('rule_id'), timetable=tt).delete()
            elif action == 'add_card':
                ok = _save_card(request, tt, None)
                back = f"{request.path}?tab=lessons" + (f"&stream={request.POST.get('filter_stream')}" if request.POST.get('filter_stream') else '')
            elif action == 'edit_card':
                card = get_object_or_404(LessonCard, pk=request.POST.get('card'), timetable=tt)
                _save_card(request, tt, card)
                back = f"{request.path}?tab=lessons" + (f"&stream={request.POST.get('filter_stream')}" if request.POST.get('filter_stream') else '')
            elif action == 'delete_card':
                LessonCard.objects.filter(pk=request.POST.get('card'), timetable=tt).delete()
                messages.success(request, 'Lesson removed.')
                back = f"{request.path}?tab=lessons" + (f"&stream={request.POST.get('filter_stream')}" if request.POST.get('filter_stream') else '')
            elif action == 'fill':
                back = _fill_from_allocations(request, tt)
            elif action == 'teacher':
                t = get_object_or_404(StaffMember, pk=request.POST.get('teacher'))
                lim, _ = TeacherLimit.objects.get_or_create(timetable=tt, teacher=t)
                lim.unavailable = sorted(request.POST.getlist('off'))
                mp = request.POST.get('max_per_day') or ''
                lim.max_per_day = int(mp) if mp.isdigit() and int(mp) > 0 else None
                mn = request.POST.get('min_per_day') or ''
                lim.min_per_day = int(mn) if mn.isdigit() and int(mn) > 0 else None
                lim.save()
                messages.success(request, f'Availability saved for {t.full_name}.')
                back = f"{request.path}?tab=teachers&teacher={t.pk}"
            elif action == 'room':
                name = (request.POST.get('name') or '').strip()
                if name and not TTRoom.objects.filter(name__iexact=name).exists():
                    TTRoom.objects.create(name=name[:60], kind=(request.POST.get('kind') or '')[:40],
                                          capacity=int(request.POST['capacity']) if (request.POST.get('capacity') or '').isdigit() else None)
                    messages.success(request, f'Room {name} added.')
            elif action == 'delete_room':
                TTRoom.objects.filter(pk=request.POST.get('room')).delete()
        return redirect(back)
    ctx = {'tt': tt, 'tab': tab, 'tabs': TABS, 'periods': list(tt.periods.all()), 'presets': [(k, v[0]) for k, v in PRESETS.items()],
           'kinds': TTPeriod.KIND, 'weekdays': list(enumerate(DAY_NAMES)), 'rooms': TTRoom.objects.all()}
    lesson_periods = [p for p in ctx['periods'] if p.kind == 'LESSON']
    ctx['slots_per_week'] = len(lesson_periods) * len(tt.days)
    ctx['lesson_count'] = len(lesson_periods)
    ctx['dpw_choices'] = [(n, f'{n} (Mon' + (f'–{DAY_SHORT[n - 1]}' if n > 1 else '') + ')') for n in range(1, 8)]
    brk = [(i, sum(1 for q in ctx['periods'] if q.kind == 'LESSON' and q.order < p.order), int((datetime.combine(date.today(), p.end) - datetime.combine(date.today(), p.start)).seconds / 60), p.label)
           for i, p in enumerate([q for q in ctx['periods'] if q.kind != 'LESSON'], start=1)][:4]
    ctx['break_defaults'] = (brk + [(k, '', '', '') for k in range(len(brk) + 1, 5)])[:4]
    streams = _streams()
    ctx['streams'] = streams
    if tab == 'lessons':
        sid = request.GET.get('stream', '')
        cards = tt.cards.select_related('subject', 'teacher', 'room').prefetch_related('streams')
        if sid.isdigit():
            cards = cards.filter(streams__pk=int(sid)).distinct()
        ctx.update(cards=cards, filter_stream=sid, subjects=Subject.objects.order_by('code', 'name'),
                   teachers=StaffMember.objects.filter(active=True).order_by('full_name'))
        load = defaultdict(int)
        for c in tt.cards.prefetch_related('streams'):
            for s in c.streams.all():
                load[s.pk] += c.per_week
        ctx['stream_load'] = [(s, load.get(s.pk, 0)) for s in streams]
        try:
            from analytics.models import SubjectAllocation
            ctx['alloc_count'] = SubjectAllocation.objects.count()
            subject_ids = SubjectAllocation.objects.values_list('subject_id', flat=True).distinct()
            ctx['alloc_subjects'] = Subject.objects.filter(pk__in=subject_ids).order_by('code', 'name')
        except Exception:
            ctx['alloc_count'] = 0
    if tab == 'teachers':
        teachers = StaffMember.objects.filter(active=True).order_by('full_name')
        tid = request.GET.get('teacher', '')
        teacher = teachers.filter(pk=tid).first() if tid.isdigit() else None
        loads = {r['teacher']: r['n'] for r in tt.cards.values('teacher').annotate(n=Sum('per_week'))}
        ctx.update(teacher_rows=[(t, loads.get(t.pk, 0)) for t in teachers if loads.get(t.pk) or t == teacher], teacher=teacher,
                   all_teachers=teachers)
        if teacher:
            lim = TeacherLimit.objects.filter(timetable=tt, teacher=teacher).first()
            ctx['limit'] = lim
            ctx['off'] = set(lim.unavailable or []) if lim else set()
            ctx['lesson_periods'] = lesson_periods
            ctx['days'] = tt.day_list
    if tab == 'rules':
        from school.models import ClassLevel
        ctx.update(rules=tt.subject_rules.select_related('subject_a', 'subject_b', 'class_level'), rule_choices=SubjectRule.RULES,
                   subjects=Subject.objects.filter(pk__in=tt.cards.values('subject')).order_by('name'),
                   levels=sorted(ClassLevel.objects.filter(streams__lesson_cards__timetable=tt).distinct(), key=lambda c: sort_key(c.name)))
    if tab == 'generate':
        ctx['result'] = tt.last_result
        ctx['card_count'] = tt.cards.count()
        ctx['lessons_needed'] = tt.cards.aggregate(n=Sum('per_week'))['n'] or 0
        ctx['locked'] = tt.placements.filter(locked=True).count()
    return render(request, 'timetabling/setup.html', ctx)


def _build_bells(request, tt):
    """Quick set-up: days per week, periods per day, lesson length, start time and breaks."""
    from datetime import datetime, timedelta
    p = request.POST
    try:
        n = max(1, min(int(p.get('periods_per_day') or 8), 16))
        length = max(10, min(int(p.get('lesson_minutes') or 40), 120))
        start = datetime.combine(datetime.today(), parse_time(p.get('start_time') or '08:00'))
        dpw = max(1, min(int(p.get('days_per_week') or 5), 7))
    except (TypeError, ValueError):
        messages.error(request, 'Check the numbers.')
        return f"{request.path}?tab=periods"
    breaks = {}
    for k in range(1, 5):
        after, mins = p.get(f'break_after_{k}') or '', p.get(f'break_minutes_{k}') or ''
        if after.isdigit() and mins.isdigit() and 0 < int(after) < n and int(mins) > 0:
            label = (p.get(f'break_label_{k}') or 'Break').strip()[:30]
            breaks[int(after)] = (int(mins), label, 'LUNCH' if 'lunch' in label.lower() else 'BREAK')
    Placement.objects.filter(timetable=tt).delete()
    tt.periods.all().delete()
    t, order = start, 1
    for i in range(1, n + 1):
        end = t + timedelta(minutes=length)
        TTPeriod.objects.create(timetable=tt, order=order, label=f'Lesson {i}', start=t.time(), end=end.time(), kind='LESSON')
        order, t = order + 1, end
        if i in breaks:
            mins, label, kind = breaks[i]
            end = t + timedelta(minutes=mins)
            TTPeriod.objects.create(timetable=tt, order=order, label=label, start=t.time(), end=end.time(), kind=kind)
            order, t = order + 1, end
    tt.days = list(range(dpw))
    tt.save(update_fields=['days', 'updated_at'])
    messages.success(request, f'{dpw} days a week × {n} lessons a day ({n * dpw} lessons a week), ending at {t:%H:%M}. Generate again.')
    return f"{request.path}?tab=periods"


def _save_card(request, tt, card):
    subject = Subject.objects.filter(pk=request.POST.get('subject')).first()
    teacher = StaffMember.objects.filter(pk=request.POST.get('teacher')).first()
    streams = list(Stream.objects.filter(pk__in=request.POST.getlist('streams')))
    try:
        per_week, doubles = int(request.POST.get('per_week') or 0), int(request.POST.get('doubles') or 0)
    except ValueError:
        per_week, doubles = 0, 0
    if not subject or not teacher or not streams:
        messages.error(request, 'Choose the subject, the teacher and at least one class.')
        return False
    if per_week < 1 or per_week > 20 or doubles < 0 or doubles * 2 > per_week:
        messages.error(request, 'Lessons per week must be 1–20, and doubles at most half of them.')
        return False
    room = TTRoom.objects.filter(pk=request.POST.get('room') or 0).first()
    card = card or LessonCard(timetable=tt)
    card.subject, card.teacher, card.per_week, card.doubles, card.room = subject, teacher, per_week, doubles, room
    if request.POST.get('week_pattern') in ('BOTH', 'A', 'B'):
        card.week_pattern = request.POST['week_pattern']
    card.save()
    card.streams.set(streams)
    messages.success(request, f'{subject.name} · {teacher.full_name}: {per_week} lessons a week' + (f' ({doubles} double)' if doubles else '') + '.')
    return True


def _fill_from_allocations(request, tt):
    """Create a lesson for every subject teacher allocation (Exam analytics → Subject teachers)."""
    from analytics.models import SubjectAllocation
    made = 0
    for a in SubjectAllocation.objects.select_related('stream', 'subject', 'teacher'):
        raw = request.POST.get(f'per_{a.subject_id}') or ''
        if not raw.isdigit() or int(raw) == 0:
            continue
        per_week = int(raw)
        doubles = int(request.POST.get(f'dbl_{a.subject_id}') or 0) if (request.POST.get(f'dbl_{a.subject_id}') or '').isdigit() else 0
        doubles = min(doubles, per_week // 2)
        if LessonCard.objects.filter(timetable=tt, subject=a.subject, streams=a.stream).exists():
            continue
        c = LessonCard.objects.create(timetable=tt, subject=a.subject, teacher=a.teacher, per_week=per_week, doubles=doubles)
        c.streams.add(a.stream)
        made += 1
    messages.success(request, f'{made} lessons created from the subject teachers list.')
    return f"{request.path}?tab=lessons"


# ------------------------------------------------------------------ generate
@permission_required('timetable.manage')
def tt_generate(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    if request.method != 'POST':
        return redirect('tt_setup', pk=pk)
    if not tt.periods.filter(kind='LESSON').exists() or not tt.cards.exists():
        messages.error(request, 'Add bell times and lessons first.')
        return redirect(f'/timetables/{tt.pk}/setup/?tab=generate')
    seconds = min(90, max(5, int(request.POST.get('seconds') or 25)))
    res = generate(tt, time_limit=seconds, user=request.user)
    if res['complete']:
        messages.success(request, f"Timetable generated: all {res['placed']} lessons placed with no clashes in {res['seconds']} s.")
    else:
        messages.warning(request, f"{res['placed']} of {res['units']} lessons placed; {len(res['unplaced'])} need attention (see the list below).")
    return redirect(f'/timetables/{tt.pk}/setup/?tab=generate')


# ------------------------------------------------------------------ viewing and adjusting
def _grid_context(tt, kind, obj):
    periods = list(tt.periods.all())
    qs = tt.placements.select_related('card__subject', 'card__teacher', 'card__room', 'period').prefetch_related('card__streams')
    if kind == 'class':
        qs = qs.filter(card__streams=obj)
    elif kind == 'teacher':
        qs = qs.filter(card__teacher=obj)
    elif kind == 'room':
        qs = qs.filter(card__room=obj)
    cells = {(pl.day, pl.period_id): pl for pl in qs}
    colours = {sid: ttpdf.PALETTE[i % len(ttpdf.PALETTE)] for i, sid in enumerate(sorted({pl.card.subject_id for pl in cells.values()}))}
    rows = []
    for d, name, short in tt.day_list:
        row = []
        for p in periods:
            pl = cells.get((d, p.pk))
            row.append({'p': p, 'pl': pl, 'colour': colours.get(pl.card.subject_id) if pl else ''})
        rows.append({'day': d, 'name': name, 'cells': row})
    ctx = {'periods': periods, 'rows': rows, 'count': len(cells)}
    if kind in ('class', 'teacher'):
        cards = list(tt.cards.filter(**({'streams': obj} if kind == 'class' else {'teacher': obj})).select_related('subject', 'teacher').prefetch_related('streams'))
        ctx['tray'] = [{'card': c, 'length': ln, 'count': n, 'colour': colours.get(c.subject_id) or ttpdf.PALETTE[c.subject_id % len(ttpdf.PALETTE)]}
                       for c, ln, n in _free_units(tt, cards)]
    return ctx


@permission_required('timetable.view')
def tt_view(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    can_manage = request_has_permission(request, 'timetable.manage')
    kind = request.GET.get('kind', 'class')
    streams = _streams()
    teachers = list(StaffMember.objects.filter(lesson_cards__timetable=tt).distinct().order_by('full_name'))
    rooms = list(TTRoom.objects.filter(lessoncard__timetable=tt).distinct())
    options = {'class': streams, 'teacher': teachers, 'room': rooms}.get(kind)
    if options is None:
        raise Http404
    oid = request.GET.get('id', '')
    obj = next((o for o in options if str(o.pk) == oid), options[0] if options else None)
    ctx = {'tt': tt, 'kind': kind, 'obj': obj, 'options': options, 'can_manage': can_manage, 'streams': streams, 'teachers': teachers, 'rooms': rooms}
    if obj:
        ctx.update(_grid_context(tt, kind, obj))
    return render(request, 'timetabling/view.html', ctx)


def _targets(tt, length, day, period):
    """Cells a lesson of `length` would occupy if dropped on (day, period), or (None, reason)."""
    if period.kind != 'LESSON':
        return None, 'That period is a break.'
    lessons = list(tt.periods.filter(kind='LESSON'))
    idx = {p.pk: i for i, p in enumerate(lessons)}
    start = idx[period.pk]
    if length > 1:
        if start + 1 >= len(lessons) or lessons[start + 1].order != period.order + 1:
            return None, 'A double lesson needs two periods in a row without a break.'
        return [(day, lessons[start]), (day, lessons[start + 1])], ''
    return [(day, period)], ''


def _unit_info(tt, card_id, unit):
    return list(Placement.objects.filter(timetable=tt, card_id=card_id, unit=unit).select_related('period').order_by('period__order'))


def _free_units(tt, cards):
    """Lessons of these cards not yet on the timetable: [(card, length, count)]."""
    out = []
    placed = defaultdict(lambda: defaultdict(int))
    for pl in Placement.objects.filter(timetable=tt, card__in=cards).values('card_id', 'unit'):
        placed[pl['card_id']][pl['unit']] += 1
    for c in cards:
        units = placed[c.pk]
        d_placed = sum(1 for n in units.values() if n >= 2)
        s_placed = sum(1 for n in units.values() if n == 1)
        mult = 2 if tt.weeks == 2 and c.week_pattern == 'BOTH' else 1
        d_left = max(0, c.doubles * mult - d_placed)
        s_left = max(0, (c.per_week - 2 * c.doubles) * mult - s_placed)
        if d_left:
            out.append((c, 2, d_left))
        if s_left:
            out.append((c, 1, s_left))
    return out


def _json_or_redirect(request, ok, msg, back):
    if request.headers.get('x-requested-with') == 'fetch':
        return JsonResponse({'ok': ok, 'message': msg}, status=200 if ok else 409)
    (messages.success if ok else messages.error)(request, msg)
    return redirect(back)


@permission_required('timetable.manage')
def tt_slots(request, pk):
    """For drag and drop: which cells a dragged lesson may go to (green) and why others are blocked (red)."""
    tt = get_object_or_404(Timetable, pk=pk)
    if request.GET.get('placement'):
        pl = get_object_or_404(Placement, pk=request.GET['placement'], timetable=tt)
        card, group = pl.card, _unit_info(tt, pl.card_id, pl.unit)
        length, exclude = len(group), (pl.card_id, pl.unit)
    else:
        card = get_object_or_404(LessonCard, pk=request.GET.get('card'), timetable=tt)
        length, exclude = int(request.GET.get('length') or 1), None
    out = {}
    for d in tt.cycle_days:
        for p in tt.periods.filter(kind='LESSON'):
            cells, why = _targets(tt, length, d, p)
            problems = [why] if not cells else check_cells(tt, card, cells, exclude=exclude)
            out[f'{d}:{p.pk}'] = '' if not problems else ' '.join(problems)
    return JsonResponse({'cells': out})


@permission_required('timetable.manage')
@require_POST
def tt_move(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    back = request.POST.get('next') or f'/timetables/{pk}/view/'
    pl = get_object_or_404(Placement, pk=request.POST.get('placement'), timetable=tt)
    action = request.POST.get('action')
    if action == 'lock':
        new = not pl.locked
        Placement.objects.filter(timetable=tt, card=pl.card, unit=pl.unit).update(locked=new)
        return _json_or_redirect(request, True, f'{pl.card.subject.name} {"locked: the generator will keep it here" if new else "unlocked"}.', back)
    if action == 'unplace':
        Placement.objects.filter(timetable=tt, card=pl.card, unit=pl.unit).delete()
        return _json_or_redirect(request, True, f'{pl.card.subject.name} taken off the timetable (it waits in "Lessons to place").', back)
    try:
        day, period = int(request.POST.get('day')), get_object_or_404(TTPeriod, pk=request.POST.get('period'), timetable=tt)
    except (TypeError, ValueError):
        return _json_or_redirect(request, False, 'Choose where to put the lesson.', back)
    group = _unit_info(tt, pl.card_id, pl.unit)
    targets, why = _targets(tt, len(group), day, period)
    if not targets:
        return _json_or_redirect(request, False, why, back)
    problems = check_cells(tt, pl.card, targets, exclude=(pl.card_id, pl.unit))
    if problems and len(group) == 1:
        # aSc-style swap: dropping a single lesson onto another single lesson of the same class swaps them if both fit
        other = Placement.objects.filter(timetable=tt, day=day, period=period, card__streams__in=pl.card.streams.all()).exclude(card=pl.card).first()
        if other and len(_unit_info(tt, other.card_id, other.unit)) == 1:
            src_day, src_period = pl.day, pl.period
            both = [(pl.card_id, pl.unit), (other.card_id, other.unit)]
            p1 = check_cells(tt, pl.card, targets, exclude=both)
            p2 = check_cells(tt, other.card, [(src_day, src_period)], exclude=both)
            if not p1 and not p2 and not other.locked:
                other.day, other.period = src_day, src_period
                other.save(update_fields=['day', 'period', 'updated_at'])
                pl.day, pl.period = day, period
                pl.save(update_fields=['day', 'period', 'updated_at'])
                return _json_or_redirect(request, True, f'Swapped {pl.card.subject.name} and {other.card.subject.name}.', back)
    if problems and not request.POST.get('force'):
        return _json_or_redirect(request, False, 'Not moved: ' + ' '.join(problems), back)
    for g, (d, p) in zip(group, targets):
        g.day, g.period = d, p
        g.save(update_fields=['day', 'period', 'updated_at'])
    return _json_or_redirect(request, True, f'{pl.card.subject.name} moved to {tt.day_label(day)} {period.label}.', back)


@permission_required('timetable.manage')
@require_POST
def tt_place(request, pk):
    """Drop a lesson from 'Lessons to place' onto the grid."""
    tt = get_object_or_404(Timetable, pk=pk)
    back = request.POST.get('next') or f'/timetables/{pk}/view/'
    card = get_object_or_404(LessonCard, pk=request.POST.get('card'), timetable=tt)
    length = 2 if request.POST.get('length') == '2' else 1
    if not any(c == card and ln == length for c, ln, _ in _free_units(tt, [card])):
        return _json_or_redirect(request, False, f'All {card.subject.name} lessons are already on the timetable.', back)
    try:
        day, period = int(request.POST.get('day')), get_object_or_404(TTPeriod, pk=request.POST.get('period'), timetable=tt)
    except (TypeError, ValueError):
        return _json_or_redirect(request, False, 'Choose where to put the lesson.', back)
    targets, why = _targets(tt, length, day, period)
    if not targets:
        return _json_or_redirect(request, False, why, back)
    problems = check_cells(tt, card, targets)
    if problems:
        return _json_or_redirect(request, False, 'Not placed: ' + ' '.join(problems), back)
    unit = (Placement.objects.filter(timetable=tt, card=card).order_by('-unit').values_list('unit', flat=True).first() or 0) + 1
    for d, p in targets:
        Placement.objects.create(timetable=tt, card=card, day=d, period=p, unit=unit)
    return _json_or_redirect(request, True, f'{card.subject.name} placed on {tt.day_label(day)} {period.label}.', back)


@permission_required('timetable.view')
def tt_summary(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    mode = request.GET.get('mode', 'classes')
    periods = [p for p in tt.periods.all() if p.kind == 'LESSON']
    placements = list(tt.placements.select_related('card__subject', 'card__teacher').prefetch_related('card__streams'))
    by_class, by_teacher, _ = ttpdf._index(placements)
    colours = {sid: ttpdf.PALETTE[i % len(ttpdf.PALETTE)] for i, sid in enumerate(sorted({pl.card.subject_id for pl in placements}))}
    if mode == 'teachers':
        entities = list(StaffMember.objects.filter(lesson_cards__timetable=tt).distinct().order_by('full_name'))
        index = by_teacher
    else:
        entities = _streams()
        index = by_class
    rows = []
    for e in entities:
        cells = index.get(e.pk, {})
        out = []
        for d in tt.cycle_days:
            for p in periods:
                pl = cells.get((d, p.pk))
                out.append({'pl': pl, 'colour': colours.get(pl.card.subject_id) if pl else '', 'first': p == periods[0]})
        rows.append({'e': e, 'cells': out, 'count': len(cells)})
    hidden = 0
    if not request.GET.get('all'):
        hidden = sum(1 for r in rows if not r['count'])
        rows = [r for r in rows if r['count']]
    return render(request, 'timetabling/summary.html', {'tt': tt, 'mode': mode, 'periods': periods, 'days': tt.day_list, 'rows': rows, 'hidden': hidden})


@permission_required('timetable.view')
def tt_pdf(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    kind = request.GET.get('kind', 'class')
    oid = request.GET.get('id', '')
    school = request.current_school
    if kind == 'class':
        used = set(tt.cards.values_list('streams', flat=True))
        streams = [s for s in _streams() if str(s.pk) == oid] if oid else [s for s in _streams() if s.pk in used]
        data, name = ttpdf.class_pdf(tt, school, streams), 'class-timetables'
    elif kind == 'teacher':
        teachers = list(StaffMember.objects.filter(lesson_cards__timetable=tt).distinct().order_by('full_name'))
        teachers = [t for t in teachers if not oid or str(t.pk) == oid]
        data, name = ttpdf.teacher_pdf(tt, school, teachers), 'teacher-timetables'
    elif kind == 'room':
        rooms = [r for r in TTRoom.objects.filter(lessoncard__timetable=tt).distinct() if not oid or str(r.pk) == oid]
        data, name = ttpdf.room_pdf(tt, school, rooms), 'room-timetables'
    elif kind == 'summary':
        used = set(tt.cards.values_list('streams', flat=True))
        data, name = ttpdf.summary_pdf(tt, school, [s for s in _streams() if s.pk in used]), 'master-timetable-classes'
    elif kind == 'summary_teachers':
        teachers = list(StaffMember.objects.filter(lesson_cards__timetable=tt).distinct().order_by('full_name'))
        data, name = ttpdf.summary_pdf(tt, school, [], mode='teachers', teachers=teachers), 'master-timetable-teachers'
    else:
        raise Http404
    resp = HttpResponse(data, content_type='application/pdf')
    resp['Content-Disposition'] = f'inline; filename="{name}.pdf"'
    return resp


@permission_required('timetable.manage')
def tt_publish(request, pk):
    tt = get_object_or_404(Timetable, pk=pk)
    if request.method != 'POST':
        return redirect('tt_view', pk=pk)
    with transaction.atomic():
        Timetable.objects.exclude(pk=tt.pk).update(status='DRAFT')
        tt.status = 'PUBLISHED'
        tt.save(update_fields=['status', 'updated_at'])
        Lesson.objects.filter(from_timetable=True).delete()
        rows = []
        for pl in tt.placements.select_related('card__subject', 'card__teacher', 'card__room', 'period').prefetch_related('card__streams__class_level'):
            for s in pl.card.streams.all():
                rows.append(Lesson(school_id=tt.school_id, class_level=s.class_level, stream=s, subject=pl.card.subject, teacher=pl.card.teacher,
                                   day=pl.day % 7, week=('' if tt.weeks != 2 else ('A' if pl.day < 7 else 'B')), start_time=pl.period.start, end_time=pl.period.end, room=pl.card.room.name if pl.card.room else '',
                                   from_timetable=True))
        Lesson.objects.bulk_create(rows)
    messages.success(request, f'{tt.name} published. Teachers and families now see it, and the Timetable page shows {len(rows)} lessons.')
    return redirect('tt_view', pk=pk)


def my_timetable(request):
    """Teachers see their own timetable; learners and parents their class timetable (published timetable)."""
    if not request.user.is_authenticated:
        return redirect('login')
    tt = Timetable.objects.filter(status='PUBLISHED').first()
    if not tt:
        messages.info(request, 'No timetable has been published yet.')
        return redirect('dashboard')
    staff = StaffMember.objects.filter(user=request.user).first()
    if staff:
        ctx = {'tt': tt, 'kind': 'teacher', 'obj': staff, 'mine': True}
        ctx.update(_grid_context(tt, 'teacher', staff))
        return render(request, 'timetabling/view.html', ctx)
    students = list(Student.objects.filter(user=request.user, stream__isnull=False))
    g = Guardian.objects.filter(user=request.user).first()
    if g:
        students += list(g.students.filter(status='ACTIVE', stream__isnull=False))
    if not students:
        raise Http404
    s = students[0]
    if request.GET.get('student'):
        s = next((x for x in students if str(x.pk) == request.GET['student']), s)
    ctx = {'tt': tt, 'kind': 'class', 'obj': s.stream, 'mine': True, 'family_students': students, 'student': s}
    ctx.update(_grid_context(tt, 'class', s.stream))
    return render(request, 'timetabling/view.html', ctx)
