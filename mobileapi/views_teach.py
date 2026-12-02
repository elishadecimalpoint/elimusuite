"""Teachers: timetable, class attendance, marks entry (all accept offline replays)."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date

from school.models import AttendanceRecord, AuditEvent, Examination, Mark, ComponentMark, StaffMember, Stream, Student, Subject
from .auth import api, body, replay, ApiError


def _student(s, **extra):
    return {'id': s.pk, 'adm': s.admission_number, 'name': s.full_name, 'first_name': s.first_name, 'gender': s.gender,
            'class': str(s.class_level), 'stream': s.stream.name if s.stream else '', 'stream_id': s.stream_id, **extra}


def timetable_entries(tt, *, teacher=None, stream=None):
    from timetabling.models import Placement, DAY_NAMES
    qs = Placement.objects.filter(timetable=tt).select_related('period', 'card__subject', 'card__teacher', 'card__room').prefetch_related('card__streams__class_level')
    if teacher is not None:
        qs = qs.filter(card__teacher=teacher)
    if stream is not None:
        qs = qs.filter(card__streams=stream)
    out = []
    for p in qs.order_by('day', 'period__order'):
        out.append({'day': p.day, 'day_name': DAY_NAMES[p.day] if p.day < len(DAY_NAMES) else str(p.day), 'period': p.period.label,
                    'order': p.period.order, 'start': p.period.start.strftime('%H:%M'), 'end': p.period.end.strftime('%H:%M'),
                    'subject': p.card.subject.name, 'code': p.card.subject.code or '', 'teacher': p.card.teacher.full_name,
                    'classes': ', '.join(str(s) for s in p.card.streams.all()), 'room': p.card.room.name if p.card.room else ''})
    return out


@api(perm='timetable.view')
def my_timetable(request):
    from timetabling.models import Timetable
    tt = Timetable.objects.filter(status='PUBLISHED').first()
    staff = StaffMember.objects.filter(user=request.user).first()
    if not tt:
        return {'published': False, 'entries': []}
    return {'published': True, 'name': tt.name, 'weeks': tt.weeks, 'entries': timetable_entries(tt, teacher=staff) if staff else []}


def _my_streams(request):
    staff = StaffMember.objects.filter(user=request.user).first()
    mine = set()
    if staff:
        from analytics.models import SubjectAllocation
        mine |= set(SubjectAllocation.objects.filter(Q(teacher=staff) | Q(co_teachers=staff)).values_list('stream_id', flat=True))
        mine |= set(Stream.objects.filter(class_teacher=staff).values_list('pk', flat=True)) if hasattr(Stream, 'class_teacher') else set()
    return mine


@api(perm='attendance.manage')
def classes(request):
    mine = _my_streams(request)
    from school.cbc import sort_key
    streams = sorted(Stream.objects.select_related('class_level'), key=lambda s: (s.pk not in mine, sort_key(s.class_level.name), s.name))
    counts = {}
    for sid in Student.objects.filter(status='ACTIVE').values_list('stream_id', flat=True):
        counts[sid] = counts.get(sid, 0) + 1
    return {'classes': [{'id': s.pk, 'name': str(s), 'grade': str(s.class_level), 'grade_id': s.class_level_id, 'mine': s.pk in mine,
                         'learners': counts.get(s.pk, 0)} for s in streams]}


@api(perm='attendance.manage')
def attendance_sheet(request):
    stream = Stream.objects.filter(pk=request.GET.get('stream') or 0).select_related('class_level').first()
    if not stream:
        raise ApiError('Choose a class.')
    day = parse_date(request.GET.get('date', '')) or timezone.localdate()
    students = list(Student.objects.filter(status='ACTIVE', stream=stream).select_related('class_level', 'stream').order_by('last_name', 'first_name'))
    recs = {r.student_id: r for r in AttendanceRecord.objects.filter(date=day, student__in=students)}
    return {'class': str(stream), 'stream_id': stream.pk, 'date': day.isoformat(),
            'learners': [_student(s, status=recs[s.pk].status if s.pk in recs else '', reason=recs[s.pk].reason if s.pk in recs else '') for s in students]}


@api(perm='attendance.manage', methods=('POST',))
def attendance_save(request):
    data = body(request)

    def run():
        day = parse_date(str(data.get('date', ''))) or timezone.localdate()
        if day > timezone.localdate() + timedelta(days=1):
            raise ApiError('Attendance cannot be marked for a future date.')
        allowed = {c[0] for c in AttendanceRecord._meta.get_field('status').choices}
        rows = data.get('records') or []
        ids = [int(r.get('student')) for r in rows if str(r.get('student', '')).isdigit()]
        students = {s.pk: s for s in Student.objects.filter(pk__in=ids, status='ACTIVE')}
        saved = 0
        with transaction.atomic():
            for r in rows:
                st = students.get(int(r.get('student'))) if str(r.get('student', '')).isdigit() else None
                status = str(r.get('status', '')).upper()
                if not st or status not in allowed:
                    continue
                AttendanceRecord.objects.update_or_create(student=st, date=day, defaults={'status': status, 'reason': str(r.get('reason', ''))[:255], 'recorded_by': request.user})
                saved += 1
            AuditEvent.objects.create(user=request.user, action='ATTENDANCE_APP', model_name='AttendanceRecord', object_reference=str(day), details=f'{saved} learners via app')
        return {'saved': saved, 'date': day.isoformat()}
    return replay(request, data.get('client_id'), run)


@api(perm='exams.marks')
def exams(request):
    since = timezone.localdate() - timedelta(days=400)
    qs = Examination.objects.select_related('class_level', 'term', 'academic_year').filter(Q(date__isnull=True) | Q(date__gte=since)).order_by('-academic_year__name', '-term__start_date', 'class_level__name', 'name')[:150]
    return {'exams': [{'id': e.pk, 'name': e.name, 'grade': str(e.class_level), 'grade_id': e.class_level_id, 'term': e.term.name,
                       'year': str(e.academic_year), 'mode': e.component_mode, 'max': e.maximum_marks, 'project_max': e.project_maximum} for e in qs]}


@api(perm='exams.marks')
def marks_sheet(request, pk):
    from analytics.marks_views import _subjects, _students, _existing
    from analytics.components import out_of
    exam = Examination.objects.select_related('class_level').filter(pk=pk).first()
    if not exam:
        raise ApiError('Exam not found.', 404)
    subjects = _subjects(exam)
    subject = next((s for s in subjects if str(s.pk) == request.GET.get('subject', '')), None)
    stream_id = request.GET.get('stream', '')
    streams = sorted({s.stream for s in _students(exam) if s.stream}, key=lambda s: s.name)
    out = {'exam': {'id': exam.pk, 'name': exam.name, 'grade': str(exam.class_level), 'mode': exam.component_mode},
           'subjects': [{'id': s.pk, 'name': s.name, 'code': s.code or ''} for s in subjects],
           'streams': [{'id': s.pk, 'name': s.name} for s in streams]}
    if subject:
        students = _students(exam, int(stream_id) if stream_id.isdigit() else None)
        existing = _existing(exam, subject, students)
        w_max, p_max = out_of(exam, subject)
        out.update({'subject': {'id': subject.pk, 'name': subject.name}, 'written_max': w_max, 'project_max': p_max,
                    'learners': [_student(s, written=_num(existing[s.pk]['written']), project=_num(existing[s.pk]['project']),
                                          status=existing[s.pk]['status'] or '') for s in students]})
    return out


def _num(v):
    return None if v is None else float(v)


@api(perm='exams.marks', methods=('POST',))
def marks_save(request, pk):
    from analytics.components import parse_value, save_entry, out_of, ComponentError
    data = body(request)

    def run():
        exam = Examination.objects.select_related('class_level').filter(pk=pk).first()
        if not exam:
            raise ApiError('Exam not found.', 404)
        subject = Subject.objects.filter(pk=data.get('subject') or 0).first()
        if not subject:
            raise ApiError('Choose a subject.')
        w_max, p_max = out_of(exam, subject)
        mode = exam.component_mode
        teacher = StaffMember.objects.filter(user=request.user).first()
        rows = data.get('entries') or []
        ids = [int(r.get('student')) for r in rows if str(r.get('student', '')).isdigit()]
        students = {s.pk: s for s in Student.objects.filter(pk__in=ids, status='ACTIVE', class_level=exam.class_level)}
        saved, errors = 0, []
        with transaction.atomic():
            for r in rows:
                st = students.get(int(r.get('student'))) if str(r.get('student', '')).isdigit() else None
                if not st:
                    continue
                status = str(r.get('status') or '').upper()
                try:
                    w = parse_value(r.get('written'), w_max, f'{st.full_name} written') if mode in ('WRITTEN', 'BOTH') else None
                    p = parse_value(r.get('project'), p_max, f'{st.full_name} project') if mode in ('PROJECT', 'BOTH') else None
                except ComponentError as exc:
                    errors.append(str(exc))
                    continue
                save_entry(exam, st, subject, w, p, status if status in ('X', 'Y') else '', teacher)
                saved += 1
        return {'saved': saved, 'errors': errors[:20]}
    return replay(request, data.get('client_id'), run)
