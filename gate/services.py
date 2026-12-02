"""Gate scan rules, parent SMS and absence alerts."""
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from school.models import Student, AttendanceRecord, AuditEvent, SchoolProfile
from school.portal_services import send_sms
from school.tenant import set_current_school_id, reset_current_school_id
from .models import GateSettings, GateScan, AbsenceAlertRun

DUPLICATE_MINUTES = 2


class _Safe(dict):
    def __missing__(self, key):
        return '{' + key + '}'


def _clock(dt):
    return timezone.localtime(dt).strftime('%I:%M %p').lstrip('0')


def guardian_phones(student):
    seen, out = set(), []
    for g in student.guardians.all():
        p = (g.phone or '').strip()
        key = ''.join(ch for ch in p if ch.isdigit())[-9:]
        if p and key not in seen:
            seen.add(key)
            out.append(p)
    return out


def boarder_ids():
    try:
        from boarding.models import Allocation
        return set(Allocation.objects.filter(active=True).values_list('student_id', flat=True))
    except Exception:
        return set()


def find_learner(code):
    code = (code or '').strip()
    if not code:
        return None
    return Student.objects.select_related('class_level', 'stream').filter(admission_number__iexact=code).first()


def _fill(template, school, student, when=None, day=None):
    return template.format_map(_Safe(school=school.name if school else 'School', learner=student.first_name, name=student.full_name,
                                     adm=student.admission_number, time=_clock(when) if when else '',
                                     date=(day or timezone.localdate()).strftime('%a %d %b'), **{'class': str(student.class_level)}))[:480]


@transaction.atomic
def record_scan(student, *, school, user=None, direction='AUTO', method='SCAN', when=None):
    """Returns (scan or None, message, tone). Direction AUTO: first scan of the day is an arrival, then it alternates."""
    cfg = GateSettings.for_school(school.pk)
    when = when or timezone.now()
    day = timezone.localtime(when).date()
    if student.status != 'ACTIVE':
        return None, f'{student.full_name} is not an active learner.', 'error'
    last = GateScan.objects.filter(student=student, date=day).order_by('-scanned_at').first()
    if direction == 'AUTO':
        direction = 'OUT' if last and last.direction == 'IN' else 'IN'
    if last and last.direction == direction and (when - last.scanned_at).total_seconds() < DUPLICATE_MINUTES * 60:
        verb = 'arrived' if direction == 'IN' else 'left'
        return None, f'{student.full_name} already {verb} at {_clock(last.scanned_at)} — ignored the repeat scan.', 'warning'
    local = timezone.localtime(when)
    late = direction == 'IN' and not (last and last.direction in ('IN', 'OUT')) and local.time() > cfg.late_after
    scan = GateScan.objects.create(student=student, direction=direction, scanned_at=when, date=day, method=method, late=late, scanned_by=user)

    if direction == 'IN' and cfg.mark_register:
        rec = AttendanceRecord.objects.filter(student=student, date=day).first()
        status = 'LATE' if late else 'PRESENT'
        if rec is None:
            AttendanceRecord.objects.create(student=student, date=day, status=status, reason='Gate scan', recorded_by=user)
        elif rec.status == 'ABSENT':
            rec.status, rec.reason = 'LATE', f'Arrived {_clock(when)} (gate)'
            rec.save(update_fields=['status', 'reason', 'updated_at'])

    send = cfg.sms_on_arrival if direction == 'IN' else cfg.sms_on_departure
    if send:
        template = cfg.arrival_template if direction == 'IN' else cfg.departure_template
        for phone in guardian_phones(student)[:1]:
            scan.sms = send_sms(recipient=phone, message=_fill(template, school, student, when, day), user=user)
            scan.save(update_fields=['sms', 'updated_at'])
    verb = 'Arrived' if direction == 'IN' else 'Left'
    note = f'{verb}: {student.full_name} ({student.admission_number}, {student.class_level}) at {_clock(when)}' + (' — LATE' if late else '')
    if scan.sms_id:
        note += ' · parent notified'
    return scan, note, ('warning' if late else 'success')


def not_arrived(day=None):
    """Active day scholars with no arrival scan and no present/late/excused register mark for the day."""
    day = day or timezone.localdate()
    arrived = set(GateScan.objects.filter(date=day, direction='IN').values_list('student_id', flat=True))
    marked = set(AttendanceRecord.objects.filter(date=day, status__in=['PRESENT', 'LATE', 'EXCUSED']).values_list('student_id', flat=True))
    skip = arrived | marked | boarder_ids()
    return [s for s in Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').prefetch_related('guardians')
            .order_by('class_level__name', 'stream__name', 'last_name') if s.pk not in skip]


def day_scholar_count():
    b = boarder_ids()
    return sum(1 for pk in Student.objects.filter(status='ACTIVE').values_list('pk', flat=True) if pk not in b)


def send_absence_alerts(school, *, user=None, trigger='MANUAL', day=None):
    day = day or timezone.localdate()
    cfg = GateSettings.for_school(school.pk)
    if AbsenceAlertRun.objects.filter(date=day).exists():
        return None
    rows = not_arrived(day)
    sms = 0
    for s in rows:
        for phone in guardian_phones(s):
            send_sms(recipient=phone, message=_fill(cfg.absence_template, school, s, day=day), user=user)
            sms += 1
    run = AbsenceAlertRun.objects.create(date=day, trigger=trigger, learners=len(rows), sms_sent=sms, run_by=user,
                                         note='' if rows else 'Every day scholar had arrived.')
    AuditEvent.objects.create(user=user, action='ABSENCE_ALERTS', model_name='AbsenceAlertRun', object_reference=str(day),
                              details=f'{trigger}: {len(rows)} learners, {sms} SMS')
    return run


def run_scheduled(today=None, stdout=None):
    """Daily job: for schools with automatic alerts on, send them on weekdays when the gate was actually used."""
    today = today or timezone.localdate()
    results = []
    if today.weekday() >= 5:
        return results
    for school in SchoolProfile.objects.filter(status='ACTIVE').order_by('id'):
        token = set_current_school_id(school.pk)
        try:
            cfg = GateSettings.all_objects.filter(school=school, absence_alerts=True).first()
            if not cfg:
                continue
            total = day_scholar_count()
            arrived = GateScan.objects.filter(date=today, direction='IN').values('student').distinct().count()
            if not total or arrived * 100 < cfg.min_scans_for_alerts * total:
                msg = f'{school.name}: skipped — only {arrived} of {total} day scholars scanned in.'
            else:
                run = send_absence_alerts(school, trigger='AUTO', day=today)
                msg = f'{school.name}: ' + (f'{run.learners} absent, {run.sms_sent} SMS.' if run else 'already sent today.')
            results.append(msg)
            if stdout:
                stdout.write(msg)
        finally:
            reset_current_school_id(token)
    return results
