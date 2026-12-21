"""Lesson-by-lesson attendance and syllabus (curriculum) coverage tracking."""
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from academics.models import Strand, SubStrand
from school.access_control import permission_required, request_has_permission
from school.models import Lesson, Student, StaffMember, AttendanceRecord, ClassLevel, Subject, Term
from school.simple_page import page, badge, link, button, money
from timetabling.models import Timetable
from .models import LessonRegister, LessonAttendanceMark, CoverageRecord

ATT_NAV = [('lesson_attendance_home', 'Lesson registers'), ('lesson_attendance_report', 'Missed lessons report')]
COV_NAV = [('coverage_home', 'Coverage by subject'), ('coverage_overview', 'School overview')]
STATUSES = ['PRESENT', 'ABSENT', 'LATE', 'EXCUSED']


def _parse_date(value):
    try:
        return timezone.datetime.strptime(value, '%Y-%m-%d').date() if value else timezone.localdate()
    except ValueError:
        return timezone.localdate()


def lessons_on(date):
    tt = Timetable.objects.filter(status='PUBLISHED').first()
    week = tt.week_of(date) if tt else ''
    qs = Lesson.objects.filter(day=date.weekday()).select_related('class_level', 'stream', 'subject', 'teacher')
    if week:
        qs = qs.filter(Q(week='') | Q(week=week))
    return qs.order_by('start_time', 'class_level__name')


def lesson_learners(lesson):
    qs = Student.objects.filter(class_level=lesson.class_level, status='ACTIVE')
    if lesson.stream_id:
        qs = qs.filter(stream=lesson.stream)
    return qs.order_by('last_name', 'first_name')


@permission_required('attendance.view')
def lesson_attendance_home(request):
    date = _parse_date(request.GET.get('date'))
    me = StaffMember.objects.filter(user=request.user).first()
    show_all = request.GET.get('all') == '1' or not me
    lessons = lessons_on(date)
    if not show_all:
        lessons = lessons.filter(teacher=me)
    registers = {r.lesson_id: r for r in LessonRegister.objects.filter(date=date)}
    can = request_has_permission(request, 'attendance.manage')
    rows = []
    for l in lessons:
        r = registers.get(l.pk)
        if r:
            absent = r.marks.filter(status='ABSENT').count()
            state = badge(f'Taken · {absent} absent', 'warn' if absent else 'ok')
        else:
            state = badge('Not taken', 'muted' if date > timezone.localdate() else 'bad')
        rows.append([f'{l.start_time:%H:%M}–{l.end_time:%H:%M}', str(l.class_level) + (f' {l.stream.name}' if l.stream_id else ''), l.subject.name, l.teacher.full_name, state,
                     button(reverse('lesson_register', args=[l.pk, date.isoformat()]), 'Open register' if can else 'View') if date <= timezone.localdate() else ''])
    prev_d, next_d = date - timedelta(days=1), date + timedelta(days=1)
    nav_html = (f'<div class="es-card es-card-body d-flex gap-2 flex-wrap align-items-center mb-3 no-print"><a class="btn btn-soft btn-sm" href="?date={prev_d}{"" if not show_all or not me else "&all=1"}">← {prev_d:%a %d %b}</a>'
                f'<strong>{date:%A %d %B %Y}</strong><a class="btn btn-soft btn-sm" href="?date={next_d}{"" if not show_all or not me else "&all=1"}">{next_d:%a %d %b} →</a>'
                f'<form method="get" class="d-flex gap-1 ms-auto"><input type="date" name="date" value="{date}" class="form-control form-control-sm">'
                + (f'<label class="small d-flex align-items-center gap-1"><input type="checkbox" name="all" value="1" {"checked" if request.GET.get("all") == "1" else ""}> All teachers</label>' if me else '')
                + '<button class="btn btn-sm btn-soft">Go</button></form></div>')
    taken = len([l for l in lessons if l.pk in registers])
    return page(request, kicker='Teaching', title='Lesson attendance', intro='Mark who is in each lesson, not just who came to school. Lessons come from the published timetable.',
                nav=ATT_NAV, active='lesson_attendance_home', kpis=[('Lessons today', len(rows)), ('Registers taken', taken), ('Still to take', len(rows) - taken, '#dc2626' if len(rows) - taken else None)],
                extra_html=mark_safe(nav_html), table={'headers': ['Time', 'Class', 'Subject', 'Teacher', 'Register', ''], 'rows': rows, 'empty': 'No lessons on this day. Publish a timetable first, or pick another date.'})


@permission_required('attendance.view')
def lesson_register(request, lesson_id, date):
    lesson = get_object_or_404(Lesson.objects.select_related('class_level', 'stream', 'subject', 'teacher'), pk=lesson_id)
    d = _parse_date(date)
    if d > timezone.localdate():
        raise Http404('Registers cannot be taken for a future date.')
    can = request_has_permission(request, 'attendance.manage')
    reg = LessonRegister.objects.filter(lesson=lesson, date=d).first()
    learners = list(lesson_learners(lesson))
    existing = {m.student_id: m.status for m in reg.marks.all()} if reg else {}
    if request.method == 'POST' and can:
        reg, _ = LessonRegister.objects.get_or_create(lesson=lesson, date=d, defaults={'taken_by': request.user})
        reg.topic = (request.POST.get('topic') or '')[:200]
        reg.taken_by = request.user
        reg.save()
        for s in learners:
            status = request.POST.get(f's{s.pk}')
            if status in STATUSES:
                LessonAttendanceMark.objects.update_or_create(register=reg, student=s, defaults={'status': status, 'school': reg.school})
        messages.success(request, 'Register saved.')
        return redirect(f"{reverse('lesson_attendance_home')}?date={d}")
    daily = {a.student_id: a.status for a in AttendanceRecord.objects.filter(date=d, student__in=learners)}
    csrf = get_token(request)
    rows_html = ''
    for s in learners:
        cur = existing.get(s.pk, 'PRESENT')
        flag = ' <span class="badge text-bg-warning">absent from school today</span>' if daily.get(s.pk) == 'ABSENT' else ''
        radios = ''.join(f'<label class="me-3"><input type="radio" name="s{s.pk}" value="{st}" {"checked" if cur == st else ""} {"disabled" if not can else ""}> {st.title()}</label>' for st in STATUSES)
        rows_html += f'<tr><td>{escape(s.full_name)}{flag}</td><td class="text-muted small">{escape(s.admission_number)}</td><td>{radios}</td></tr>'
    all_present = ('<button type="button" class="btn btn-soft btn-sm" onclick="document.querySelectorAll(\'input[value=PRESENT]\').forEach(r=>r.checked=true)">Mark everyone present</button>' if can else '')
    html = (f'<form method="post" class="es-card"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><div class="es-card-body">'
            f'<div class="d-flex gap-2 flex-wrap align-items-end mb-3"><div class="flex-grow-1"><label class="form-label small fw-semibold">Topic taught (optional)</label>'
            f'<input name="topic" class="form-control" maxlength="200" value="{escape(reg.topic if reg else "")}" {"readonly" if not can else ""}></div>{all_present}</div>'
            f'<div class="table-responsive"><table class="table an-table"><thead><tr><th>Learner</th><th>Adm no.</th><th>Attendance</th></tr></thead><tbody>{rows_html or "<tr><td colspan=3 class=muted>No learners in this class.</td></tr>"}</tbody></table></div>'
            + ('<button class="btn btn-primary">Save register</button>' if can else '') + '</div></form>')
    return page(request, kicker='Lesson attendance', title=f'{lesson.subject.name} · {lesson.class_level}{" " + lesson.stream.name if lesson.stream_id else ""}',
                intro=f'{d:%A %d %B %Y}, {lesson.start_time:%H:%M}–{lesson.end_time:%H:%M}. Teacher: {lesson.teacher.full_name}.', nav=ATT_NAV, active='lesson_attendance_home',
                actions=[(f"{reverse('lesson_attendance_home')}?date={d}", 'Back to the day')], extra_html=mark_safe(html))


@permission_required('attendance.view')
def lesson_attendance_report(request):
    end = _parse_date(request.GET.get('end'))
    start = _parse_date(request.GET.get('start')) if request.GET.get('start') else end - timedelta(days=30)
    class_level = ClassLevel.objects.filter(pk=request.GET.get('class') or 0).first()
    marks = LessonAttendanceMark.objects.filter(register__date__range=(start, end))
    if class_level:
        marks = marks.filter(student__class_level=class_level)
    absent = marks.filter(status='ABSENT')
    per = {}
    for m in absent.select_related('student', 'student__class_level', 'register'):
        row = per.setdefault(m.student_id, {'s': m.student, 'abs': 0, 'skipped': 0})
        row['abs'] += 1
    daily_present = set(AttendanceRecord.objects.filter(date__range=(start, end), status__in=['PRESENT', 'LATE']).values_list('student_id', 'date'))
    for m in absent.select_related('register'):
        if (m.student_id, m.register.date) in daily_present:
            per[m.student_id]['skipped'] += 1
    totals = marks.values('student').annotate(n=Count('id'))
    total_by = {t['student']: t['n'] for t in totals}
    ordered = sorted(per.values(), key=lambda r: (-r['skipped'], -r['abs']))[:100]
    rows = [[r['s'].full_name, str(r['s'].class_level), total_by.get(r['s'].pk, 0), r['abs'], r['skipped'],
             f"{(r['abs'] * 100 / total_by[r['s'].pk]):.0f}%" if total_by.get(r['s'].pk) else '—'] for r in ordered]
    opts = ''.join(f'<option value="{c.pk}" {"selected" if class_level and class_level.pk == c.pk else ""}>{escape(c.name)}</option>' for c in ClassLevel.objects.order_by('name'))
    bar = (f'<form method="get" class="es-card es-card-body d-flex gap-2 flex-wrap align-items-end mb-3 no-print"><div><label class="small d-block">From</label><input type="date" name="start" value="{start}" class="form-control form-control-sm"></div>'
           f'<div><label class="small d-block">To</label><input type="date" name="end" value="{end}" class="form-control form-control-sm"></div>'
           f'<div><label class="small d-block">Class</label><select name="class" class="form-select form-select-sm"><option value="">All</option>{opts}</select></div><button class="btn btn-sm btn-soft">Filter</button></form>')
    return page(request, kicker='Lesson attendance', title='Missed lessons report',
                intro='“Skipped” counts lessons a learner missed on a day they were marked present at school, the pattern to follow up first.', nav=ATT_NAV, active='lesson_attendance_report',
                kpis=[('Absences in lessons', absent.count()), ('Skipped while at school', sum(r['skipped'] for r in per.values()), '#dc2626')], extra_html=mark_safe(bar),
                table={'headers': ['Learner', 'Class', 'Lessons registered', 'Absent', 'Skipped (at school)', 'Absent %'], 'rows': rows, 'numeric': {2, 3, 4, 5}, 'empty': 'No lesson absences in this period.'})


# ================================================================== coverage
def _current_term():
    today = timezone.localdate()
    return Term.objects.filter(start_date__lte=today, end_date__gte=today).first() or Term.objects.filter(is_current=True).first() or Term.objects.order_by('-start_date').first()


def _can_update_coverage(request):
    return request_has_permission(request, 'curriculum.manage') or request_has_permission(request, 'lessonplans.manage')


@permission_required('curriculum.view')
def coverage_home(request):
    term = Term.objects.filter(pk=request.GET.get('term') or 0).first() or _current_term()
    class_level = ClassLevel.objects.filter(pk=request.GET.get('class') or 0).first()
    subject = Subject.objects.filter(pk=request.GET.get('subject') or 0).first()
    can = _can_update_coverage(request)
    me = StaffMember.objects.filter(user=request.user).first()
    if request.method == 'POST' and can and term:
        ss = get_object_or_404(SubStrand, pk=request.POST.get('sub_strand'))
        cl = get_object_or_404(ClassLevel, pk=request.POST.get('class_level'))
        status = request.POST.get('status')
        if status not in ('', 'IN_PROGRESS', 'COVERED'):
            status = 'IN_PROGRESS'
        if status == '':
            CoverageRecord.objects.filter(sub_strand=ss, class_level=cl, term=term).delete()
        else:
            try:
                taught = max(0, min(int(request.POST.get('lessons') or 0), 200))
            except ValueError:
                taught = 0
            CoverageRecord.objects.update_or_create(sub_strand=ss, class_level=cl, term=term, defaults={
                'school': ss.school, 'status': status, 'lessons_taught': taught, 'teacher': me, 'notes': (request.POST.get('notes') or '')[:240],
                'date_covered': timezone.localdate() if status == 'COVERED' else None})
        messages.success(request, 'Coverage updated.')
        return redirect(request.get_full_path())
    sel = ''.join([
        '<form method="get" class="es-card es-card-body d-flex gap-2 flex-wrap align-items-end mb-3 no-print">',
        '<div><label class="small d-block">Term</label><select name="term" class="form-select form-select-sm">' + ''.join(f'<option value="{t.pk}" {"selected" if term and t.pk == term.pk else ""}>{escape(str(t))} {t.academic_year.name}</option>' for t in Term.objects.select_related('academic_year').order_by('-start_date')) + '</select></div>',
        '<div><label class="small d-block">Class</label><select name="class" class="form-select form-select-sm">' + ''.join(f'<option value="{c.pk}" {"selected" if class_level and c.pk == class_level.pk else ""}>{escape(c.name)}</option>' for c in ClassLevel.objects.order_by('name')) + '</select></div>',
        '<div><label class="small d-block">Subject</label><select name="subject" class="form-select form-select-sm">' + ''.join(f'<option value="{s.pk}" {"selected" if subject and s.pk == subject.pk else ""}>{escape(s.name)}</option>' for s in Subject.objects.order_by('name')) + '</select></div>',
        '<button class="btn btn-sm btn-primary">Show</button></form>'])
    tables, kpis = [], []
    if term and class_level and subject:
        recs = {r.sub_strand_id: r for r in CoverageRecord.objects.filter(term=term, class_level=class_level)}
        csrf = get_token(request)
        total = covered = lessons_taught = planned = 0
        for st in Strand.objects.filter(subject=subject, class_level=class_level).prefetch_related('sub_strands'):
            rows = []
            for ss in st.sub_strands.all():
                r = recs.get(ss.pk)
                total += 1
                planned += ss.suggested_lessons
                if r:
                    lessons_taught += r.lessons_taught
                    covered += r.status == 'COVERED'
                state = badge('Covered', 'ok') if r and r.status == 'COVERED' else badge('In progress', 'warn') if r else badge('Not started')
                form = ''
                if can:
                    opts = ''.join(f'<option value="{v}" {"selected" if (r.status if r else "") == v else ""}>{lab}</option>' for v, lab in [('', 'Not started'), ('IN_PROGRESS', 'In progress'), ('COVERED', 'Covered')])
                    form = (f'<form method="post" class="d-flex gap-1"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="sub_strand" value="{ss.pk}"><input type="hidden" name="class_level" value="{class_level.pk}">'
                            f'<select name="status" class="form-select form-select-sm" style="width:130px">{opts}</select><input name="lessons" type="number" min="0" max="200" value="{r.lessons_taught if r else 0}" class="form-control form-control-sm" style="width:70px" title="Lessons taught"><button class="btn btn-sm btn-soft">Save</button></form>')
                rows.append([ss.name, ss.suggested_lessons, r.lessons_taught if r else 0, state, mark_safe(form) if form else ''])
            tables.append({'title': st.name, 'headers': ['Sub-strand', 'Suggested lessons', 'Taught', 'Status', 'Update' if can else ''], 'rows': rows, 'numeric': {1, 2}})
        pct = round(covered * 100 / total) if total else 0
        kpis = [('Sub-strands covered', f'{covered} / {total}'), ('Coverage', f'{pct}%', '#15803d' if pct >= 60 else '#b45309'), ('Lessons taught', f'{lessons_taught} / {planned}')]
        if not total:
            tables = [{'headers': ['Notice'], 'rows': [['No strands are set up for this subject and class yet. Add them under Curriculum.']]}]
    return page(request, kicker='Teaching', title='Syllabus coverage', intro='Track how much of the curriculum has been taught, strand by strand, so gaps show up before the exams.',
                nav=COV_NAV, active='coverage_home', kpis=kpis, extra_html=mark_safe(sel), tables=tables or [{'headers': ['Notice'], 'rows': [['Choose a term, class and subject.']]}])


@permission_required('curriculum.view')
def coverage_overview(request):
    term = Term.objects.filter(pk=request.GET.get('term') or 0).first() or _current_term()
    rows = []
    if term:
        recs = CoverageRecord.objects.filter(term=term, status='COVERED').values('class_level', 'sub_strand__strand__subject').annotate(n=Count('id'))
        done = {(r['class_level'], r['sub_strand__strand__subject']): r['n'] for r in recs}
        groups = Strand.objects.values('class_level', 'subject').annotate(n=Count('sub_strands'))
        names_c = {c.pk: c.name for c in ClassLevel.objects.all()}
        names_s = {s.pk: s.name for s in Subject.objects.all()}
        for g in sorted(groups, key=lambda g: (names_c.get(g['class_level'], ''), names_s.get(g['subject'], ''))):
            total, d = g['n'], done.get((g['class_level'], g['subject']), 0)
            if not total:
                continue
            pct = round(d * 100 / total)
            bar = mark_safe(f'<div style="background:#e5e7eb;border-radius:6px;height:10px;width:140px;display:inline-block;vertical-align:middle"><div style="background:{"#15803d" if pct >= 60 else "#b45309" if pct >= 30 else "#dc2626"};width:{pct}%;height:10px;border-radius:6px"></div></div> {pct}%')
            rows.append([names_c.get(g['class_level'], '—'), names_s.get(g['subject'], '—'), f'{d} / {total}', bar])
    opts = ''.join(f'<option value="{t.pk}" {"selected" if term and t.pk == term.pk else ""}>{escape(str(t))} {t.academic_year.name}</option>' for t in Term.objects.select_related('academic_year').order_by('-start_date'))
    bar = f'<form method="get" class="es-card es-card-body d-flex gap-2 align-items-end mb-3 no-print"><div><label class="small d-block">Term</label><select name="term" class="form-select form-select-sm">{opts}</select></div><button class="btn btn-sm btn-soft">Show</button></form>'
    return page(request, kicker='Teaching', title='Coverage across the school', intro='Share of sub-strands marked covered for every class and subject this term.', nav=COV_NAV, active='coverage_overview',
                extra_html=mark_safe(bar), table={'headers': ['Class', 'Subject', 'Covered', 'Progress'], 'rows': rows, 'empty': 'No curriculum strands set up yet.'})
