"""Dashboard performance panel (this term compared with the previous term) and the "registers not taken" alert."""
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from school.models import AttendanceRecord, Examination, FeeCharge, Mark, Payment, Stream, Student, Term
from .models import LeavingRecord, StaffAttendance


def _terms(today):
    cur = Term.objects.filter(start_date__lte=today, end_date__gte=today).order_by('-start_date').first() or Term.objects.filter(is_current=True).first() or Term.objects.order_by('-start_date').first()
    prev = Term.objects.filter(start_date__lt=cur.start_date).order_by('-start_date').first() if cur else None
    return cur, prev


def _pct(num, den):
    return (Decimal(num) * 100 / Decimal(den)) if den else None


def _mean_score(term):
    exam = Examination.objects.filter(term=term).exclude(marks__isnull=True).order_by('-date', '-pk').first()
    if not exam:
        return None, ''
    vals = [m.score * 100 / exam.maximum_marks for m in Mark.objects.filter(examination=exam).exclude(status__in=('X', 'Y'))]
    return (sum(vals) / len(vals) if vals else None), exam.name


def _stats(term, with_finance):
    s, e = term.start_date, term.end_date
    out = {}
    if with_finance:
        collected = Payment.objects.filter(status='ACTIVE', payment_date__range=(s, e)).aggregate(t=Sum('amount'))['t'] or 0
        billed = FeeCharge.objects.filter(term=term).aggregate(t=Sum('amount'))['t'] or 0
        paid_for = Payment.objects.filter(status='ACTIVE', term=term).aggregate(t=Sum('amount'))['t'] or 0
        out.update(collected=Decimal(collected), rate=_pct(paid_for, billed), billed=Decimal(billed))
    att = AttendanceRecord.objects.filter(date__range=(s, e)).aggregate(all=Count('id'), ok=Count('id', filter=Q(status__in=('PRESENT', 'LATE'))))
    out['attendance'] = _pct(att['ok'], att['all'])
    sa = StaffAttendance.objects.filter(date__range=(s, e)).aggregate(all=Count('id'), ok=Count('id', filter=Q(status__in=('PRESENT', 'LATE', 'OFFICIAL'))))
    out['staff'] = _pct(sa['ok'], sa['all'])
    out['admissions'] = Student.objects.filter(admission_date__range=(s, e)).count()
    out['left'] = LeavingRecord.objects.filter(status='ISSUED', issued_on__range=(s, e)).count()
    out['mean'], out['mean_exam'] = _mean_score(term)
    return out


def _delta(cur, prev, kind, prev_name):
    if cur is None or prev is None:
        return 'No comparison', 'muted'
    d = Decimal(cur) - Decimal(prev)
    if kind == 'money':
        if prev == 0:
            return 'No comparison', 'muted'
        d = d * 100 / Decimal(prev)
        txt = f'{d:+.1f}% vs {prev_name}'
    elif kind == 'rate':
        txt = f'{d:+.1f} pts vs {prev_name}'
    else:
        txt = f'{d:+.0f} vs {prev_name}' if d else f'No change vs {prev_name}'
    return txt, ('ok' if d > 0 else 'bad' if d < 0 else 'muted')


def performance(today=None, with_finance=False):
    """List of {label, value, sub, tone} for the dashboard, or None when the school has no terms set up."""
    today = today or timezone.localdate()
    cur, prev = _terms(today)
    if not cur:
        return None
    a = _stats(cur, with_finance)
    b = _stats(prev, with_finance) if prev else {}
    pn = prev.name if prev else ''
    fmt = lambda v, f: '—' if v is None else f(v)
    cards = []

    def add(label, value, kind, key, good_when_up=True):
        sub, tone = _delta(a.get(key), b.get(key), kind, pn)
        if not good_when_up and tone in ('ok', 'bad'):
            tone = 'bad' if tone == 'ok' else 'ok'
        cards.append({'label': label, 'value': value, 'sub': sub, 'tone': tone})
    if with_finance:
        add('Fees collected', f'KES {a["collected"]:,.0f}', 'money', 'collected')
        add('Collection rate', fmt(a['rate'], lambda v: f'{v:.1f}%'), 'rate', 'rate')
    add('Learner attendance', fmt(a['attendance'], lambda v: f'{v:.1f}%'), 'rate', 'attendance')
    add('Staff attendance', fmt(a['staff'], lambda v: f'{v:.1f}%'), 'rate', 'staff')
    add('New admissions', str(a['admissions']), 'count', 'admissions')
    add('Learners who left', str(a['left']), 'count', 'left', good_when_up=False)
    add('Mean score' + (f' · {a["mean_exam"]}' if a['mean_exam'] else ''), fmt(a['mean'], lambda v: f'{v:.1f}%'), 'rate', 'mean')
    return {'term': cur.name, 'previous': pn, 'cards': cards}


def registers_missing(today=None, now=None):
    """Streams with active learners whose register has not been taken today (weekdays, after 9 am)."""
    today = today or timezone.localdate()
    now = now or timezone.localtime()
    if today.weekday() > 4 or now.hour < 9:
        return []
    streams = {sid: f'{cl} {st}'.strip() for sid, st, cl in Student.objects.filter(status='ACTIVE', stream__isnull=False).values_list('stream_id', 'stream__name', 'class_level__name').distinct()}
    if not streams or not AttendanceRecord.objects.exists():
        return []
    taken = set(Student.objects.filter(attendance_records__date=today).values_list('stream_id', flat=True).distinct())
    return sorted(name for sid, name in streams.items() if sid not in taken)
