"""Parents and learners: children, fees and M-Pesa, attendance, report cards, timetable."""
from decimal import Decimal

from django.db.models import Count, Sum
from django.http import Http404
from django.utils import timezone

from school.models import AttendanceRecord, FeeCharge, Guardian, Payment, Student, Term
from .auth import api, body, ApiError
from .views_teach import timetable_entries

Z = Decimal('0')


def family_students(request):
    g = Guardian.objects.filter(user=request.user).first()
    if g:
        return list(g.students.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('first_name'))
    return list(Student.objects.filter(user=request.user).select_related('class_level', 'stream'))


def _child(request, pk):
    s = next((x for x in family_students(request) if x.pk == int(pk)), None)
    if not s:
        raise ApiError('Learner not found.', 404)
    return s


def money(v):
    return float((v or Z).quantize(Decimal('0.01')))


def balance(s):
    charged = FeeCharge.objects.filter(student=s).aggregate(t=Sum('amount'))['t'] or Z
    paid = Payment.objects.filter(student=s, status='ACTIVE').aggregate(t=Sum('amount'))['t'] or Z
    return charged, paid, charged - paid


def attendance_summary(s):
    term = Term.objects.filter(is_current=True).first()
    qs = AttendanceRecord.objects.filter(student=s)
    if term:
        qs = qs.filter(date__gte=term.start_date, date__lte=term.end_date)
    counts = {r['status']: r['n'] for r in qs.values('status').annotate(n=Count('id'))}
    total = sum(counts.values())
    present = counts.get('PRESENT', 0) + counts.get('LATE', 0)
    return {'term': term.name if term else '', 'present': counts.get('PRESENT', 0), 'late': counts.get('LATE', 0), 'absent': counts.get('ABSENT', 0),
            'excused': counts.get('EXCUSED', 0), 'rate': round(present * 100 / total, 1) if total else None}


@api(perm='portal.view')
def children(request):
    out = []
    for s in family_students(request):
        _, _, bal = balance(s)
        out.append({'id': s.pk, 'name': s.full_name, 'first_name': s.first_name, 'adm': s.admission_number, 'class': f'{s.class_level} {s.stream.name if s.stream else ""}'.strip(),
                    'balance': money(bal)})
    return {'children': out}


@api(perm='portal.view')
def child_detail(request, pk):
    s = _child(request, pk)
    charged, paid, bal = balance(s)
    from academics.models import ReportCard
    cards = ReportCard.objects.filter(student=s, status='PUBLISHED').select_related('term__academic_year').order_by('-term__start_date')[:12]
    payments = Payment.objects.filter(student=s, status='ACTIVE').order_by('-payment_date', '-pk')[:15]
    recent = AttendanceRecord.objects.filter(student=s).order_by('-date')[:14]
    from fintech.models import MpesaConfig
    cfg = MpesaConfig.objects.filter().first()
    return {
        'learner': {'id': s.pk, 'name': s.full_name, 'adm': s.admission_number, 'class': f'{s.class_level} {s.stream.name if s.stream else ""}'.strip(),
                    'gender': s.get_gender_display() if s.gender else ''},
        'fees': {'charged': money(charged), 'paid': money(paid), 'balance': money(bal),
                 'payments': [{'receipt': p.receipt_number, 'date': p.payment_date.isoformat(), 'amount': money(p.amount), 'method': p.get_method_display()} for p in payments],
                 'can_pay_mpesa': bool(cfg and cfg.active and getattr(cfg, 'stk_enabled', True))},
        'attendance': attendance_summary(s) | {'recent': [{'date': r.date.isoformat(), 'status': r.status} for r in recent]},
        'report_cards': [{'id': c.pk, 'title': f'{c.term.academic_year} {c.term.name}', 'pdf': f'/api/v1/children/{s.pk}/report-cards/{c.pk}/pdf'} for c in cards],
        'default_phone': (Guardian.objects.filter(user=request.user).values_list('phone', flat=True).first() or ''),
    }


@api(perm='portal.view')
def child_statement(request, pk):
    s = _child(request, pk)
    rows = [{'date': c.due_date.isoformat() if c.due_date else '', 'item': f'{c.fee_item} ({c.term.name})', 'debit': money(c.amount), 'credit': 0}
            for c in FeeCharge.objects.filter(student=s).select_related('fee_item', 'term')]
    rows += [{'date': p.payment_date.isoformat(), 'item': f'Payment {p.receipt_number} ({p.get_method_display()})', 'debit': 0, 'credit': money(p.amount)}
             for p in Payment.objects.filter(student=s, status='ACTIVE')]
    rows.sort(key=lambda r: r['date'] or '0000')
    run = 0.0
    for r in rows:
        run += r['debit'] - r['credit']
        r['balance'] = round(run, 2)
    return {'rows': rows, 'balance': round(run, 2)}


@api(perm='portal.view')
def child_timetable(request, pk):
    s = _child(request, pk)
    from timetabling.models import Timetable
    tt = Timetable.objects.filter(status='PUBLISHED').first()
    if not tt or not s.stream:
        return {'published': bool(tt), 'entries': []}
    return {'published': True, 'name': tt.name, 'entries': timetable_entries(tt, stream=s.stream)}


@api(perm='portal.view')
def child_report_pdf(request, pk, card):
    s = _child(request, pk)
    from academics.models import ReportCard
    from academics.views_reports import _pdf_response
    c = ReportCard.objects.filter(pk=card, student=s, status='PUBLISHED').select_related('student', 'term__academic_year', 'class_level', 'stream').first()
    if not c:
        raise Http404
    return _pdf_response(request, c)


@api(perm='portal.view', methods=('POST',))
def child_pay(request, pk):
    s = _child(request, pk)
    data = body(request)
    from fintech import mpesa
    from fintech.models import MpesaConfig
    cfg = MpesaConfig.objects.filter().first()
    if not cfg or not cfg.active:
        raise ApiError('M-Pesa payment is not set up for this school yet. Use the school Paybill instead.')
    from fintech.views import _callback_base
    base = _callback_base(request, cfg)
    try:
        req = mpesa.stk_push(cfg, student=s, phone=str(data.get('phone', '')), amount=str(data.get('amount', '')), callback_url=f'{base}/stk/', user=request.user)
    except mpesa.MpesaError as exc:
        raise ApiError(str(exc))
    return {'ok': True, 'message': 'Check your phone and enter your M-Pesa PIN. The payment shows here once it completes.', 'request_id': req.pk}
