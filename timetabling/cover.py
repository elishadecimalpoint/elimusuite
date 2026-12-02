"""Substitute-teacher planner: pick a date and the absent teacher(s); the planner lists their lessons, suggests free teachers
(free that period, not absent, fewest lessons and covers that day, same subject first), records the cover, prints cover slips and SMSes."""
from collections import defaultdict
from io import BytesIO

from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from school.access_control import permission_required
from school.models import StaffMember
from school.portal_services import send_sms
from .models import Timetable, Placement, LessonCard, Substitution


def _tt(request):
    pk = request.GET.get('tt') or request.POST.get('tt')
    qs = Timetable.objects.all()
    return (qs.filter(pk=pk).first() if pk and str(pk).isdigit() else None) or qs.filter(status='PUBLISHED').first() or qs.first()


def plan(tt, date, absent_ids):
    """Lessons needing cover plus ranked suggestions for each."""
    day = tt.day_index(date)
    places = list(Placement.objects.filter(timetable=tt, day=day).select_related('card__subject', 'card__teacher', 'period').prefetch_related('card__streams'))
    busy = defaultdict(set)      # period_id -> teacher ids teaching
    load = defaultdict(int)      # teacher -> lessons that day
    for pl in places:
        busy[pl.period_id].add(pl.card.teacher_id)
        load[pl.card.teacher_id] += 1
    existing = {(s.card_id, s.period_id): s for s in Substitution.objects.filter(date=date).select_related('cover')}
    covering = defaultdict(set)
    cover_count = defaultdict(int)
    for s in existing.values():
        if s.cover_id:
            covering[s.period_id].add(s.cover_id)
            cover_count[s.cover_id] += 1
    subject_teachers = defaultdict(set)
    for c in LessonCard.objects.filter(timetable=tt).values('subject_id', 'teacher_id'):
        subject_teachers[c['subject_id']].add(c['teacher_id'])
    staff = list(StaffMember.objects.filter(active=True).order_by('full_name'))
    absent = set(absent_ids)
    rows = []
    for pl in sorted((p for p in places if p.card.teacher_id in absent), key=lambda p: (p.period.order, p.card.teacher.full_name)):
        sub = existing.get((pl.card_id, pl.period_id))
        free = [t for t in staff if t.pk not in absent and t.pk not in busy[pl.period_id]
                and (t.pk not in covering[pl.period_id] or (sub and sub.cover_id == t.pk))]
        free.sort(key=lambda t: (t.pk not in subject_teachers[pl.card.subject_id], load[t.pk] + cover_count[t.pk], t.full_name))
        rows.append({'pl': pl, 'sub': sub, 'suggest': [{'t': t, 'same': t.pk in subject_teachers[pl.card.subject_id], 'load': load[t.pk] + cover_count[t.pk]} for t in free[:25]]})
    return rows


@permission_required('timetable.manage')
def cover_planner(request):
    tt = _tt(request)
    if not tt:
        messages.info(request, 'Create a timetable first.')
        return redirect('tt_list')
    date = parse_date(request.GET.get('date') or request.POST.get('date') or '') or timezone.localdate()
    absent_ids = [int(x) for x in (request.GET.getlist('absent') or request.POST.getlist('absent')) if str(x).isdigit()]
    if request.method == 'POST':
        saved, notify = 0, request.POST.get('notify') == '1'
        school = getattr(request, 'current_school', None)
        with transaction.atomic():
            for key, val in request.POST.items():
                if not key.startswith('cover_'):
                    continue
                _, card_id, period_id = key.split('_')
                pl = Placement.objects.filter(timetable=tt, card_id=card_id, period_id=period_id, day=tt.day_index(date)).select_related('card__teacher', 'card__subject', 'period').first()
                if not pl:
                    continue
                cover = StaffMember.objects.filter(pk=val).first() if val.isdigit() else None
                sub, _ = Substitution.objects.update_or_create(date=date, card=pl.card, period=pl.period, defaults={
                    'timetable': tt, 'absent_teacher': pl.card.teacher, 'cover': cover, 'reason': request.POST.get('reason', '')[:120],
                    'work_set': request.POST.get(f'work_{card_id}_{period_id}', '')[:255], 'created_by': request.user})
                saved += 1
                if notify and cover and cover.phone and not sub.notified:
                    classes = ', '.join(str(s) for s in pl.card.streams.all())
                    send_sms(recipient=cover.phone, message=(f'{school.name if school else "School"}: please cover {pl.card.subject.name} for {classes}, '
                                                             f'{date:%a %d %b} {pl.period.label} ({pl.period.start:%H:%M}) for {pl.card.teacher.full_name}.'
                                                             + (f' Work: {sub.work_set}' if sub.work_set else ''))[:480], user=request.user)
                    sub.notified = True
                    sub.save(update_fields=['notified', 'updated_at'])
        messages.success(request, f'{saved} cover lesson(s) saved' + (' and cover teachers notified by SMS.' if notify else '.'))
        q = '&'.join(f'absent={a}' for a in absent_ids)
        return redirect(f"{request.path}?tt={tt.pk}&date={date:%Y-%m-%d}&{q}")
    day = tt.day_index(date)
    teaching = StaffMember.objects.filter(lesson_cards__timetable=tt, lesson_cards__placements__day=day).annotate(n=Count('lesson_cards__placements', distinct=True)).order_by('full_name').distinct()
    already = set(Substitution.objects.filter(date=date).values_list('absent_teacher_id', flat=True))
    absent_ids = absent_ids or list(already)
    rows = plan(tt, date, absent_ids) if absent_ids else []
    subs = Substitution.objects.filter(date=date).select_related('absent_teacher', 'cover', 'card__subject', 'period').prefetch_related('card__streams')
    return render(request, 'timetabling/cover.html', {'tt': tt, 'date': date, 'day_label': tt.day_label(day), 'week': tt.week_of(date), 'teaching': teaching,
                                                       'absent_ids': absent_ids, 'rows': rows, 'subs': subs, 'timetables': Timetable.objects.all(),
                                                       'uncovered': sum(1 for r in rows if not (r['sub'] and r['sub'].cover_id))})


@permission_required('timetable.view')
def cover_slips(request):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from django.utils.html import escape
    date = parse_date(request.GET.get('date') or '') or timezone.localdate()
    subs = list(Substitution.objects.filter(date=date).select_related('absent_teacher', 'cover', 'card__subject', 'period').prefetch_related('card__streams'))
    school = getattr(request, 'current_school', None)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm, bottomMargin=12 * mm, title='Cover slips')
    ss = getSampleStyleSheet()
    story = [Paragraph(f'<b>{escape(school.name if school else "School")}</b> — Lesson cover, {date:%A %d %B %Y}', ss['Heading2'])]
    data = [['Time', 'Period', 'Class', 'Subject', 'Absent', 'Covered by', 'Work set', 'Sign']]
    for s in subs:
        data.append([f'{s.period.start:%H:%M}', s.period.label, Paragraph(escape(', '.join(str(x) for x in s.card.streams.all())), ss['BodyText']),
                     s.card.subject.name[:18], s.absent_teacher.full_name[:20], (s.cover.full_name if s.cover else 'NOT COVERED')[:20],
                     Paragraph(escape(s.work_set or ''), ss['BodyText']), ''])
    t = Table(data, repeatRows=1, colWidths=[13 * mm, 18 * mm, 24 * mm, 24 * mm, 26 * mm, 26 * mm, 37 * mm, 14 * mm])
    t.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 8), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8), ('GRID', (0, 0), (-1, -1), 0.3, colors.grey),
                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2e8f0')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    story += [t if subs else Paragraph('No cover planned for this date.', ss['Normal']), Spacer(1, 10)]
    by_cover = defaultdict(list)
    for s in subs:
        if s.cover:
            by_cover[s.cover].append(s)
    for teacher, items in sorted(by_cover.items(), key=lambda x: x[0].full_name):
        lines = '<br/>'.join(f'{s.period.start:%H:%M} {escape(s.period.label)} — {escape(s.card.subject.name)}, {escape(", ".join(str(x) for x in s.card.streams.all()))} '
                             f'(for {escape(s.absent_teacher.full_name)}){" — work: " + escape(s.work_set) if s.work_set else ""}' for s in items)
        slip = Table([[Paragraph(f'<b>COVER SLIP — {escape(teacher.full_name)}</b> · {date:%a %d %b %Y}<br/>{lines}', ss['BodyText'])]], colWidths=[182 * mm])
        slip.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.6, colors.black), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [slip, Spacer(1, 6)]
    doc.build(story)
    r = HttpResponse(buf.getvalue(), content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="cover-{date:%Y-%m-%d}.pdf"'
    return r
