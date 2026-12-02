"""Gate desk and library desk scanning from the app (camera scans, offline queue replays)."""
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from school.models import Loan, StaffMember, Student
from .auth import api, body, replay, ApiError


def _gate_one(request, item):
    from gate import services
    code = str(item.get('code', ''))[:40]
    direction = item.get('direction') if item.get('direction') in ('AUTO', 'IN', 'OUT') else 'AUTO'
    now = timezone.now()
    when = parse_datetime(str(item.get('at', ''))) or now
    if timezone.is_naive(when):
        when = timezone.make_aware(when)
    when = min(when, now)
    method = 'OFFLINE' if (now - when).total_seconds() > 120 else 'SCAN'

    def run():
        st = services.find_learner(code)
        if st is None:
            return {'ok': False, 'code': code, 'message': f'"{code}" is not a learner admission number in this school.', 'tone': 'error'}
        scan, note, tone = services.record_scan(st, school=request.current_school, user=request.user, direction=direction, method=method, when=when)
        return {'ok': scan is not None, 'code': code, 'message': note, 'tone': tone, 'direction': scan.direction if scan else '',
                'late': bool(scan and scan.late), 'learner': {'id': st.pk, 'name': st.full_name, 'adm': st.admission_number, 'class': str(st.class_level)}}
    return replay(request, item.get('client_id'), run)


@api(perm='gate.manage', methods=('POST',))
def gate_scan(request):
    data = body(request)
    if isinstance(data, list):
        return {'results': [_gate_one(request, x or {}) for x in data[:500]]}
    return _gate_one(request, data)


@api(perm='gate.view')
def gate_today(request):
    from gate import services
    from gate.models import GateScan
    day = timezone.localdate()
    scans = list(GateScan.objects.filter(date=day).select_related('student__class_level').order_by('-scanned_at')[:50])
    arrived = GateScan.objects.filter(date=day, direction='IN').values('student').distinct().count()
    left = GateScan.objects.filter(date=day, direction='OUT').values('student').distinct().count()
    return {'date': day.isoformat(), 'day_scholars': services.day_scholar_count(), 'arrived': arrived, 'left': left,
            'late': GateScan.objects.filter(date=day, late=True).count(), 'not_arrived': len(services.not_arrived(day)),
            'recent': [{'time': timezone.localtime(s.scanned_at).strftime('%H:%M'), 'name': s.student.full_name, 'adm': s.student.admission_number,
                        'class': str(s.student.class_level), 'direction': s.direction, 'late': s.late} for s in scans]}


def _borrower_json(who):
    if who is None:
        return None
    kind = 'student' if isinstance(who, Student) else 'staff'
    f = {'student': who} if kind == 'student' else {'staff': who}
    loans = Loan.objects.filter(returned_at__isnull=True, **f).select_related('copy__book').order_by('due_date')
    today = timezone.localdate()
    return {'kind': kind, 'id': who.pk, 'name': who.full_name,
            'detail': (f'{who.admission_number} · {who.class_level}' if kind == 'student' else f'Staff {who.staff_number}'),
            'loans': [{'title': l.copy.book.title, 'accession': l.copy.accession_number, 'due': l.due_date.isoformat(), 'overdue': l.due_date < today} for l in loans]}


@api(perm='library.manage', methods=('POST',))
def library_scan(request):
    from school.library_desk import process_scan
    data = body(request)
    who = None
    bk, bid = data.get('borrower_kind'), data.get('borrower_id')
    if bk == 'student' and str(bid).isdigit():
        who = Student.objects.filter(pk=bid, status='ACTIVE').select_related('class_level').first()
    elif bk == 'staff' and str(bid).isdigit():
        who = StaffMember.objects.filter(pk=bid, active=True).first()
    if data.get('clear'):
        return {'borrower': None, 'message': 'Ready for the next borrower.', 'tone': 'info'}
    code = str(data.get('code', ''))
    if not code.strip():
        raise ApiError('Scan or type a code.')
    who, note, tone = process_scan(code, who, request.user, request.current_school)
    return {'borrower': _borrower_json(who), 'message': note, 'tone': tone}
