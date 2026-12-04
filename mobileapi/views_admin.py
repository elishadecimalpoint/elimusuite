"""Administrators and bursars: dashboard, learner search and profiles, fee balances, payments."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date

from school.models import AttendanceRecord, AuditEvent, FeeCharge, Payment, StaffMember, Student, Term
from .auth import api, body, replay, page_args, ApiError
from .views_family import attendance_summary, balance, money, Z


@api(perm='dashboard.view')
def dashboard(request):
    today = timezone.localdate()
    term = Term.objects.filter(is_current=True).first()
    active = Student.objects.filter(status='ACTIVE')
    out = {'school': request.current_school.name, 'date': today.isoformat(), 'term': str(term) if term else '',
           'learners': active.count(), 'girls': active.filter(gender='F').count(), 'boys': active.filter(gender='M').count(),
           'staff': StaffMember.objects.filter(active=True).count()}
    marked = AttendanceRecord.objects.filter(date=today)
    total = marked.count()
    present = marked.filter(status__in=['PRESENT', 'LATE']).count()
    out['attendance_today'] = {'marked': total, 'present': present, 'absent': marked.filter(status='ABSENT').count(),
                               'rate': round(present * 100 / total, 1) if total else None}
    perms = request.school_permissions
    if request.user.is_superuser or 'finance.view' in perms:
        pay = Payment.objects.filter(status='ACTIVE')
        charged = FeeCharge.objects.aggregate(t=Sum('amount'))['t'] or Z
        paid_all = pay.aggregate(t=Sum('amount'))['t'] or Z
        out['fees'] = {
            'today': money(pay.filter(payment_date=today).aggregate(t=Sum('amount'))['t']),
            'week': money(pay.filter(payment_date__gte=today - timedelta(days=today.weekday())).aggregate(t=Sum('amount'))['t']),
            'term': money(pay.filter(term=term).aggregate(t=Sum('amount'))['t']) if term else 0,
            'outstanding': money(charged - paid_all),
            'recent': [{'id': p.pk, 'receipt': p.receipt_number, 'name': p.student.full_name, 'amount': money(p.amount), 'date': p.payment_date.isoformat(),
                        'method': p.get_method_display()} for p in pay.select_related('student').order_by('-pk')[:8]],
        }
    try:
        from gate.models import GateScan
        out['gate_arrivals'] = GateScan.objects.filter(date=today, direction='IN').values('student').distinct().count()
    except Exception:
        pass
    return out


def _student_row(s, bal=None):
    row = {'id': s.pk, 'adm': s.admission_number, 'name': s.full_name, 'class': f'{s.class_level} {s.stream.name if s.stream else ""}'.strip(), 'status': s.status}
    if bal is not None:
        row['balance'] = money(bal)
    return row


@api(perm='students.view')
def students(request):
    q = (request.GET.get('q') or '').strip()
    qs = Student.objects.select_related('class_level', 'stream').order_by('class_level__name', 'stream__name', 'last_name', 'first_name')
    if request.GET.get('all') != '1':
        qs = qs.filter(status='ACTIVE')
    if q:
        qs = qs.filter(Q(admission_number__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(middle_name__icontains=q)
                       | Q(guardians__phone__icontains=q)).distinct()
    page, size = page_args(request)
    total = qs.count()
    rows = list(qs[(page - 1) * size: page * size])
    show_bal = request.user.is_superuser or 'finance.view' in request.school_permissions
    return {'total': total, 'page': page, 'size': size, 'learners': [_student_row(s, balance(s)[2] if show_bal else None) for s in rows]}


@api(perm='students.view')
def student_detail(request, pk):
    s = Student.objects.select_related('class_level', 'stream').filter(pk=pk).first()
    if not s:
        raise ApiError('Learner not found.', 404)
    out = {'learner': _student_row(s) | {'gender': s.get_gender_display() if s.gender else '', 'dob': s.date_of_birth.isoformat() if s.date_of_birth else '',
                                          'admitted': s.admission_date.isoformat() if s.admission_date else ''},
           'guardians': [{'name': g.full_name, 'relationship': g.relationship, 'phone': g.phone, 'email': g.email} for g in s.guardians.all()],
           'attendance': attendance_summary(s)}
    if request.user.is_superuser or 'finance.view' in request.school_permissions:
        charged, paid, bal = balance(s)
        out['fees'] = {'charged': money(charged), 'paid': money(paid), 'balance': money(bal),
                       'payments': [{'id': p.pk, 'receipt': p.receipt_number, 'date': p.payment_date.isoformat(), 'amount': money(p.amount), 'method': p.get_method_display()}
                                    for p in Payment.objects.filter(student=s, status='ACTIVE').order_by('-payment_date', '-pk')[:10]]}
    return out


@api(perm='finance.view')
def balances(request):
    q = (request.GET.get('q') or '').strip()
    charged = {r['student']: r['t'] for r in FeeCharge.objects.values('student').annotate(t=Sum('amount'))}
    paid = {r['student']: r['t'] for r in Payment.objects.filter(status='ACTIVE').values('student').annotate(t=Sum('amount'))}
    qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream')
    if q:
        qs = qs.filter(Q(admission_number__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    rows = []
    for s in qs:
        bal = (charged.get(s.pk) or Z) - (paid.get(s.pk) or Z)
        if bal > 0 or q:
            rows.append(_student_row(s, bal))
    rows.sort(key=lambda r: -r['balance'])
    page, size = page_args(request, 50)
    return {'total': len(rows), 'outstanding': round(sum(r['balance'] for r in rows), 2), 'learners': rows[(page - 1) * size: page * size]}


@api(perm='finance.view')
def payments(request):
    q = (request.GET.get('q') or '').strip()
    qs = Payment.objects.select_related('student', 'term', 'received_by').order_by('-payment_date', '-pk')
    if q:
        qs = qs.filter(Q(receipt_number__icontains=q) | Q(student__admission_number__icontains=q) | Q(student__first_name__icontains=q)
                       | Q(student__last_name__icontains=q) | Q(reference__icontains=q))
    page, size = page_args(request)
    rows = qs[(page - 1) * size: page * size]
    return {'payments': [_payment(p) for p in rows]}


def _payment(p):
    return {'id': p.pk, 'receipt': p.receipt_number, 'date': p.payment_date.isoformat(), 'amount': money(p.amount), 'method': p.get_method_display(),
            'reference': p.reference, 'status': p.status, 'term': str(p.term), 'learner': {'id': p.student_id, 'name': p.student.full_name, 'adm': p.student.admission_number},
            'received_by': (p.received_by.get_full_name() or p.received_by.username) if p.received_by else ''}


@api(perm='finance.view')
def payment_detail(request, pk):
    p = Payment.objects.select_related('student', 'term', 'received_by').filter(pk=pk).first()
    if not p:
        raise ApiError('Receipt not found.', 404)
    _, _, bal = balance(p.student)
    return _payment(p) | {'school': request.current_school.name, 'balance_after': money(bal)}


@api(perm='finance.view')
def terms(request):
    return {'terms': [{'id': t.pk, 'name': str(t), 'current': t.is_current} for t in Term.objects.select_related('academic_year').order_by('-start_date')[:9]],
            'methods': [{'code': c, 'name': n} for c, n in Payment.METHOD if c not in ('BURSARY', 'SPONSOR')]}


@api(perm='finance.manage', methods=('POST',))
def payment_create(request):
    data = body(request)

    def run():
        from bursaries.services import record_payment
        from safeguard import twofactor
        phone = twofactor.stepup_phone(request.user, request.current_school)
        if phone:
            otp = str(data.get('otp') or '').strip()
            if not otp:
                twofactor.send_code(request.user, phone, purpose='transaction')
                raise ApiError('Enter the code we sent by SMS to confirm this payment.', 428, code='step_up', phone_hint=twofactor.hint(phone))
            ok, msg = twofactor.check(request.user, otp)
            if not ok:
                raise ApiError(msg, 400, code='step_up_failed')
        s = Student.objects.filter(pk=data.get('student') or 0).first()
        if not s:
            raise ApiError('Choose a learner.')
        try:
            amount = Decimal(str(data.get('amount', ''))).quantize(Decimal('0.01'))
        except (InvalidOperation, ValueError):
            raise ApiError('Enter the amount received.')
        if amount <= 0 or amount > Decimal('10000000'):
            raise ApiError('Enter an amount between KES 1 and 10,000,000.')
        method = str(data.get('method', 'CASH')).upper()
        if method not in {c for c, _ in Payment.METHOD} or method in ('BURSARY', 'SPONSOR'):
            raise ApiError('Choose how the money was paid.')
        reference = str(data.get('reference', '')).strip()[:100]
        if method in ('MPESA', 'BANK', 'CHEQUE') and not reference:
            raise ApiError('Enter the M-Pesa code, bank slip or cheque number.')
        if reference and Payment.objects.filter(reference__iexact=reference, status='ACTIVE').exists():
            raise ApiError(f'A receipt with reference {reference} already exists.', 409)
        term = Term.objects.filter(pk=data.get('term') or 0).first() or Term.objects.filter(is_current=True).first()
        if not term:
            raise ApiError('Set the current term first (Term dates & setup).')
        day = parse_date(str(data.get('date', ''))) or timezone.localdate()
        if day > timezone.localdate():
            raise ApiError('The payment date cannot be in the future.')
        with transaction.atomic():
            p = record_payment(student=s, term=term, amount=amount, method=method, reference=reference, notes=str(data.get('notes', ''))[:500],
                               user=request.user, date=day)
            AuditEvent.objects.create(user=request.user, action='RECEIVE_PAYMENT', model_name='Payment', object_reference=p.receipt_number,
                                      details=f'Received KSh {p.amount} via app')
        _, _, bal = balance(s)
        return _payment(p) | {'school': request.current_school.name, 'balance_after': money(bal)}
    return replay(request, data.get('client_id'), run)
