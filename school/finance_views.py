from django.contrib.auth.views import redirect_to_login
from . import funds
from .dashboard_widgets import area_chart, donut, month_starts
from .access_control import permission_required, request_has_permission
from .funds import TRANSPORT_ITEM, OTHERS_ITEM
from .tenant import get_current_school
from .access_control import request_has_permission
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.contrib import messages
from functools import wraps
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, Count, Q, F, DecimalField, ExpressionWrapper
from django.http import HttpResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .models import (FeeStructureDeletion, FeeStructureReversal, FeeStructure, FeeStructureLine, FeeItem, FeeCharge, Payment,
                     PaymentAllocation, Student, ClassLevel, Term, AcademicYear,
                     ReceiptSequence, SchoolProfile, AuditEvent, Expense, CashbookAdjustment, PettyCashTransaction)
from .finance_forms import FeeStructureForm, FeeStructureLineForm, PaymentForm, AllocationForm, ExpenseForm, CashbookAdjustmentForm

ZERO = Decimal('0.00')

def finance_access_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        from .access_control import request_has_permission
        if request_has_permission(request, 'finance.view'):
            return view(request, *args, **kwargs)
        return HttpResponseForbidden('Finance access is restricted to the Bursar, Principal and platform super administrator.')
    return wrapped

def finance_manager_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        from .access_control import request_has_permission
        if request_has_permission(request, 'finance.manage'):
            return view(request, *args, **kwargs)
        return HttpResponseForbidden('This finance action requires the Bursar or platform super administrator.')
    return wrapped


def money(value):
    return value if value is not None else ZERO


def allocated_to_charge(charge):
    return money(charge.allocations.filter(payment__status='ACTIVE').aggregate(total=Sum('amount'))['total'])


def allocated_from_payment(payment):
    
    if payment.status != 'ACTIVE':
        return ZERO
    return money(payment.allocations.aggregate(total=Sum('amount'))['total'])


def make_receipt_number():
    """Create a yearly sequential receipt number; unique field remains the final guard."""
    year = timezone.localdate().year
    with transaction.atomic():
        sequence, _ = ReceiptSequence.objects.select_for_update().get_or_create(
            year=year, defaults={'prefix': 'RCT', 'digits': 5, 'next_number': 1})
        while True:
            candidate = f'{sequence.prefix}/{year}/{sequence.next_number:0{sequence.digits}d}'
            sequence.next_number += 1
            sequence.save(update_fields=['next_number', 'updated_at'])
            if not Payment.objects.filter(receipt_number=candidate).exists():
                return candidate


def allocate_payment_oldest_first(payment):
    """Allocate a new receipt against the student's most expensive votehead first, same term."""
    remaining = payment.amount
    charges = FeeCharge.objects.filter(student=payment.student, term=payment.term).select_related('fee_item').order_by('-amount', 'due_date', 'created_at', 'pk')
    charges = funds.charges_for(charges, payment.fund)
    for charge in charges:
        paid = allocated_to_charge(charge)
        due = max(charge.amount - paid, ZERO)
        if due <= ZERO or remaining <= ZERO:
            continue
        applied = min(due, remaining)
        PaymentAllocation.objects.create(payment=payment, charge=charge, amount=applied)
        remaining -= applied
    return remaining


@finance_access_required
def finance_dashboard(request):
    today = timezone.localdate()
    charge_total = money(FeeCharge.objects.aggregate(v=Sum('amount'))['v'])
    receipt_total = money(Payment.objects.filter(status='ACTIVE').aggregate(v=Sum('amount'))['v'])
    allocated_total = money(PaymentAllocation.objects.filter(payment__status='ACTIVE').aggregate(v=Sum('amount'))['v'])
    outstanding = max(charge_total - allocated_total, ZERO)
    unallocated = max(receipt_total - allocated_total, ZERO)
    recent_payments = Payment.objects.filter(status='ACTIVE').select_related('student','term','received_by').order_by('-payment_date','-pk')[:8]
    recent_charges = FeeCharge.objects.select_related('student','fee_item','term').order_by('-created_at')[:8]
    by_method = list(Payment.objects.filter(status='ACTIVE').values('method').annotate(total=Sum('amount'), count=Count('id')).order_by('-total'))
    months = month_starts(today)
    took = {}
    for day, amount in Payment.objects.filter(status='ACTIVE', payment_date__gte=months[0]).values_list('payment_date', 'amount'):
        took[(day.year, day.month)] = took.get((day.year, day.month), ZERO) + amount
    totals = {'fees': [ZERO, ZERO], 'transport': [ZERO, ZERO], 'others': [ZERO, ZERO]}
    for row in funds.balances().values():
        for key, pair in totals.items():
            pair[0] += row[key]['charged']
            pair[1] += row[key]['paid']
    method_names = dict(Payment._meta.get_field('method').choices)
    context = {
        'collection_chart': area_chart([m.strftime('%b %Y') for m in months], [('Collected (KSh)', [round(took.get((m.year, m.month), ZERO)) for m in months])]),
        'method_donut': donut([(method_names.get(r['method'], r['method']), r['total']) for r in by_method]),
        'fund_rows': [{'name': name, 'charged': totals[k][0], 'paid': totals[k][1], 'balance': totals[k][0] - totals[k][1],
                       'percent': min(round(totals[k][1] / totals[k][0] * 100), 100) if totals[k][0] > 0 else 0, 'tone': tone}
                      for k, name, tone in (('fees', 'School fees', 'dx-1'), ('transport', 'Transport', 'dx-3'), ('others', 'Others', 'dx-6'))],
        'charge_total': charge_total, 'receipt_total': receipt_total, 'allocated_total': allocated_total,
        'outstanding': outstanding, 'unallocated': unallocated,
        'student_debtors': Student.objects.filter(status='ACTIVE').count(),
        'recent_payments': recent_payments, 'recent_charges': recent_charges, 'by_method': by_method,
        'structure_count': FeeStructure.objects.count(), 'today': today,
        'recent_payment_count': Payment.objects.filter(status='ACTIVE', payment_date=today).count(),
        'today_collected': money(Payment.objects.filter(status='ACTIVE', payment_date=today).aggregate(v=Sum('amount'))['v']),
    }
    return render(request, 'school/finance_dashboard.html', context)


def _rights(request):
    modify = request_has_permission(request, 'fees.modify')
    create = modify or request_has_permission(request, 'fees.create')
    return {'can_create': create, 'can_modify': modify, 'can_bill': request_has_permission(request, 'finance.manage')}


def fees_page(view):
    """Fee structure pages: finance staff, plus those who may create structures."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if any(request_has_permission(request, p) for p in ('finance.view', 'fees.create', 'fees.modify')):
            return view(request, *args, **kwargs)
        return HttpResponseForbidden('You do not have permission to view fee structures.')
    return wrapped


def _billed(structure):
    """Charges raised from this structure, including ones made before charges were linked to their structure."""
    legacy = FeeCharge.objects.filter(structure__isnull=True, term=structure.term, academic_year=structure.academic_year,
                                      student__class_level=structure.class_level, notes=f'Applied from fee structure: {structure.name}'[:255])
    return (FeeCharge.objects.filter(Q(structure=structure) | Q(pk__in=legacy.values('pk')))
            .select_related('student__stream', 'fee_item').order_by('student__admission_number', 'fee_item__name'))


def _audit_fee(request, action, structure, details):
    AuditEvent.objects.create(user=request.user, action=action, model_name='FeeStructure', object_reference=str(structure.pk), details=details)


@fees_page
def fee_structure_list(request):
    structures = FeeStructure.objects.select_related('class_level','academic_year','term').prefetch_related('lines__fee_item').annotate(line_count=Count('lines')).order_by('-academic_year__start_date','class_level__name')
    return render(request, 'school/fee_structure_list.html', {'structures': structures, 'deletions': FeeStructureDeletion.objects.defer('pdf').select_related('deleted_by'), **_rights(request)})


@permission_required('fees.create')
def fee_structure_create(request):
    form = FeeStructureForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        structure = form.save()
        AuditEvent.objects.create(user=request.user, action='CREATE', model_name='FeeStructure', object_reference=str(structure.pk), details=f'Created fee structure {structure.name}')
        messages.success(request, 'Fee structure created. Add its fee items and amounts next.')
        return redirect('fee_structure_detail', pk=structure.pk)
    return render(request, 'school/fee_structure_form.html', {'form': form, 'heading': 'Create fee structure'})


@fees_page
def fee_structure_detail(request, pk):
    structure = get_object_or_404(FeeStructure.objects.select_related('class_level','academic_year','term').prefetch_related('lines__fee_item'), pk=pk)
    FeeItem.objects.get_or_create(name=OTHERS_ITEM, defaults={'description': 'Optional charges'})
    rights = _rights(request)
    applied = _billed(structure).exists()
    can_add = rights['can_modify'] or (rights['can_create'] and not applied)
    if request.method == 'POST' and 'add_line' in request.POST and not can_add:
        return HttpResponseForbidden('Only the bursar can change a fee structure that has already been billed.')
    form = FeeStructureLineForm(request.POST or None)
    if request.method == 'POST' and 'add_line' in request.POST and form.is_valid():
        line = form.save(commit=False); line.structure = structure
        try:
            line.save()
            messages.success(request, f'{line.fee_item.name} was added to this fee structure.')
            return redirect('fee_structure_detail', pk=pk)
        except Exception:
            form.add_error('fee_item', 'This fee item may already exist in this structure. Check the items below.')
    return render(request, 'school/fee_structure_detail.html', {'structure': structure, 'form': form, 'lines': structure.lines.select_related('fee_item').all(), 'can_add': can_add, 'can_reverse': request_has_permission(request, 'fees.reverse'), 'reversal_history': FeeStructureReversal.objects.filter(structure_name=structure.name, class_name=structure.class_level.name, academic_year_name=structure.academic_year.name, term_name=structure.term.name).select_related('reversed_by')[:10], **rights,
                                                             'total': structure.lines.filter(optional=False).aggregate(t=Sum('amount'))['t'] or ZERO})


@finance_access_required
@require_POST
def fee_structure_apply(request, pk):
    structure = get_object_or_404(FeeStructure.objects.prefetch_related('lines'), pk=pk)
    if not structure.active:
        messages.error(request, 'This fee structure is inactive. Activate it before applying charges.')
        return redirect('fee_structure_detail', pk=pk)
    if not structure.lines.exists():
        messages.error(request, 'Add at least one fee item before applying this structure.')
        return redirect('fee_structure_detail', pk=pk)
    created = 0; skipped = 0
    with transaction.atomic():
        students = Student.objects.filter(status='ACTIVE', class_level=structure.class_level).order_by('pk')
        for student in students:
            for line in structure.lines.select_related('fee_item').filter(optional=False).exclude(fee_item__name=TRANSPORT_ITEM):
                _, was_created = FeeCharge.objects.get_or_create(
                    student=student, academic_year=structure.academic_year, term=structure.term,
                    fee_item=line.fee_item,
                    defaults={'structure': structure, 'amount': line.amount, 'due_date': line.due_date, 'notes': f'Applied from fee structure: {structure.name}'})
                if was_created:
                    created += 1
                    from .gl_services import post_fee_charge
                    post_fee_charge(_, request.user)
                else: skipped += 1
    AuditEvent.objects.create(user=request.user, action='APPLY_FEE_STRUCTURE', model_name='FeeStructure', object_reference=str(structure.pk), details=f'Created {created} charges; skipped {skipped} existing charges')
    messages.success(request, f'Applied fee structure: {created} charge(s) created; {skipped} existing charge(s) skipped to avoid duplicates.')
    return redirect('fee_structure_detail', pk=pk)


@permission_required('fees.modify')
def fee_structure_edit(request, pk):
    structure = get_object_or_404(FeeStructure, pk=pk)
    applied = _billed(structure).exists()
    form = FeeStructureForm(request.POST or None, instance=structure)
    if applied:  # learners are already billed: the name, class and term identify those bills
        for name in ('name', 'class_level', 'academic_year', 'term'):
            form.fields[name].disabled = True
    if request.method == 'POST' and form.is_valid():
        form.save()
        _audit_fee(request, 'UPDATE', structure, f'Modified fee structure {structure.name}')
        messages.success(request, 'Fee structure saved.')
        return redirect('fee_structure_detail', pk=pk)
    return render(request, 'school/fee_structure_form.html', {'form': form, 'heading': 'Edit fee structure'})


@permission_required('fees.modify')
@require_POST
def fee_line_change(request, pk, line_pk):
    line = get_object_or_404(FeeStructureLine.objects.select_related('fee_item', 'structure'), pk=line_pk, structure_id=pk)
    name, old = line.fee_item.name, line.amount
    if request.POST.get('action') == 'remove':
        line.delete()
        note = f'Removed {name} (KSh {old})'
    else:
        try:
            amount = Decimal(request.POST.get('amount', '')).quantize(Decimal('0.01'))
            if not Decimal('0') < amount < Decimal('10000000000'):
                raise ValueError
        except (ValueError, ArithmeticError):
            messages.error(request, 'Enter an amount greater than zero.')
            return redirect('fee_structure_detail', pk=pk)
        line.amount = amount
        line.save()
        note = f'Changed {name} from KSh {old} to KSh {amount}'
    _audit_fee(request, 'UPDATE', line.structure, note)
    messages.success(request, f'{note}. Bills already raised are not changed.')
    return redirect('fee_structure_detail', pk=pk)


@permission_required('finance.manage')
def fee_line_charge(request, pk, line_pk):
    """An optional item (for example under Others) is billed only to the learners ticked here."""
    line = get_object_or_404(FeeStructureLine.objects.select_related('fee_item', 'structure__term', 'structure__academic_year', 'structure__class_level'),
                             pk=line_pk, structure_id=pk, optional=True)
    structure = line.structure
    students = Student.objects.filter(status='ACTIVE', class_level=structure.class_level).select_related('stream').order_by('last_name', 'first_name')
    have = set(FeeCharge.objects.filter(term=structure.term, fee_item=line.fee_item).values_list('student_id', flat=True))
    if request.method == 'POST' and structure.active:
        from .gl_services import post_fee_charge
        made = 0
        with transaction.atomic():
            for student in students.filter(pk__in=[i for i in request.POST.getlist('learner') if i.isdigit()]):
                if student.pk in have:
                    continue
                charge = FeeCharge.objects.create(student=student, academic_year=structure.academic_year, term=structure.term, fee_item=line.fee_item,
                                                  structure=structure, amount=line.amount, due_date=line.due_date, notes=f'Optional charge: {structure.name}'[:255])
                post_fee_charge(charge, request.user)
                made += 1
            _audit_fee(request, 'OPTIONAL_CHARGE', structure, f'{line.fee_item.name}: billed {made} learner(s)')
        messages.success(request, f'{line.fee_item.name} added to {made} learner(s).')
        return redirect('fee_structure_detail', pk=pk)
    return render(request, 'school/fee_line_charge.html', {'structure': structure, 'line': line, 'rows': [(s, s.pk in have) for s in students]})


def _deletion_pdf(structure, charges, user):
    from io import BytesIO
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table
    styles = getSampleStyleSheet()
    cell = styles['BodyText']
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=f'Deleted fee structure {structure.name}')
    school = get_current_school()
    grid = [('GRID', (0, 0), (-1, -1), 0.5, colors.grey), ('BACKGROUND', (0, 0), (-1, 0), colors.lightgrey), ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    by = user.get_full_name() or user.get_username()
    story = [Paragraph(escape(school.name if school else 'School'), styles['Title']),
             Paragraph(escape(f'Deleted fee structure: {structure.name} ({structure.class_level}, {structure.term})'), styles['Heading2']),
             Paragraph(escape(f'Deleted on {timezone.localtime():%d %b %Y %H:%M} by {by}'), cell), Spacer(1, 10),
             Table([['Item', 'Amount (KSh)', 'Optional']] + [[Paragraph(escape(l.fee_item.name), cell), f'{l.amount:,.2f}', 'Yes' if l.optional else 'No']
                                                             for l in structure.lines.select_related('fee_item')], style=grid, hAlign='LEFT'),
             Spacer(1, 14), Paragraph('Affected learners as at deletion', styles['Heading3'])]
    learners = {}
    for c in charges:
        learners.setdefault(c.student, []).append(c)
    if learners:
        rows = [['Adm. no.', 'Learner', 'Stream', 'Items billed', 'Billed', 'Paid', 'Balance']]
        for s, items in learners.items():
            billed = sum((c.amount for c in items), ZERO)
            paid = sum((allocated_to_charge(c) for c in items), ZERO)
            rows.append([s.admission_number, Paragraph(escape(s.full_name), cell), s.stream.name if s.stream else '',
                         Paragraph(escape(', '.join(c.fee_item.name for c in items)), cell), f'{billed:,.2f}', f'{paid:,.2f}', f'{billed - paid:,.2f}'])
        story.append(Table(rows, colWidths=[90, 150, 60, 210, 70, 70, 70], style=grid, repeatRows=1))
    else:
        story.append(Paragraph('No learner had been billed from this structure.', cell))
    doc.build(story)
    return buf.getvalue(), len(learners)


@permission_required('fees.modify')
@require_POST
def fee_structure_delete(request, pk):
    with transaction.atomic():
        structure = get_object_or_404(FeeStructure.objects.select_for_update(), pk=pk)
        pdf, count = _deletion_pdf(structure, _billed(structure), request.user)
        record = FeeStructureDeletion.objects.create(name=structure.name, scope=f'{structure.class_level} / {structure.term}'[:200],
                                                     learners=count, deleted_by=request.user, pdf=pdf)
        _audit_fee(request, 'DELETE', structure, f'Deleted fee structure {structure.name}; PDF record {record.pk} lists {count} learner(s)')
        structure.delete()
    messages.success(request, f'Fee structure deleted. A PDF of {count} affected learner(s) is kept below. Bills already raised stay on their accounts.')
    return redirect('fee_structure_list')


@permission_required('fees.modify')
@require_POST
def fee_structure_set_status(request, pk):
    structure = get_object_or_404(FeeStructure, pk=pk)
    active = request.POST.get('active') == '1'
    if structure.active == active:
        messages.info(request, f'Fee structure is already {"active" if active else "inactive"}.')
        return redirect('fee_structure_detail', pk=pk)
    structure.active = active
    structure.save(update_fields=['active', 'updated_at'])
    _audit_fee(request, 'ACTIVATE_FEE_STRUCTURE' if active else 'DEACTIVATE_FEE_STRUCTURE',
               structure, f'Set fee structure status to {"Active" if active else "Inactive"}.')
    messages.success(request, f'Fee structure is now {"active" if active else "inactive"}.')
    return redirect('fee_structure_detail', pk=pk)


@permission_required('fees.reverse')
@require_POST
def fee_structure_reverse(request, pk):
    """Reverse unpaid charges raised by one class fee structure, keeping an audit trail."""
    reason = (request.POST.get('reason') or '').strip()
    if len(reason) < 10:
        messages.error(request, 'Enter a clear reversal reason of at least 10 characters.')
        return redirect('fee_structure_detail', pk=pk)
    with transaction.atomic():
        structure = get_object_or_404(
            FeeStructure.objects.select_for_update().select_related('class_level', 'academic_year', 'term'),
            pk=pk,
        )
        charges = list(_billed(structure).select_for_update().select_related('student', 'fee_item'))
        if not charges:
            messages.info(request, 'There are no charges from this structure to reverse.')
            return redirect('fee_structure_detail', pk=pk)
        charge_ids = [charge.pk for charge in charges]
        if PaymentAllocation.objects.filter(charge_id__in=charge_ids).exists():
            messages.error(request, 'Cannot reverse this structure while any affected charge has payment-allocation history. Resolve the receipt allocations first; payment history is preserved.')
            return redirect('fee_structure_detail', pk=pk)
        amount = sum((charge.amount for charge in charges), ZERO)
        from .gl_services import reverse_fee_charge
        for charge in charges:
            reverse_fee_charge(charge, request.user)
        FeeStructureReversal.objects.create(
            structure_name=structure.name,
            class_name=structure.class_level.name,
            academic_year_name=structure.academic_year.name,
            term_name=structure.term.name,
            reason=reason,
            charges_reversed=len(charges),
            amount_reversed=amount,
            reversed_by=request.user,
        )
        FeeCharge.objects.filter(pk__in=charge_ids).delete()
        structure.active = False
        structure.save(update_fields=['active', 'updated_at'])
        _audit_fee(request, 'REVERSE_FEE_STRUCTURE', structure, f'Reversed {len(charges)} charge(s), KSh {amount:.2f}. Reason: {reason}')
    messages.success(request, f'Reversed {len(charges)} unpaid fee charge(s) totalling KSh {amount:,.2f}. The structure is now inactive and the reversal is recorded.')
    return redirect('fee_structure_detail', pk=pk)


@fees_page
def fee_deletion_pdf(request, pk):
    record = get_object_or_404(FeeStructureDeletion, pk=pk)
    response = HttpResponse(bytes(record.pdf), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="deleted-fee-structure-{record.pk}.pdf"'
    return response


@finance_access_required
def fee_charge_list(request):
    charges = FeeCharge.objects.select_related('student','fee_item','academic_year','term','student__class_level').order_by('-created_at')
    query = request.GET.get('q','').strip(); class_id=request.GET.get('class','').strip(); term_id=request.GET.get('term','').strip()
    if query:
        charges = charges.filter(Q(student__admission_number__icontains=query)|Q(student__first_name__icontains=query)|Q(student__last_name__icontains=query)|Q(fee_item__name__icontains=query))
    if class_id: charges=charges.filter(student__class_level_id=class_id)
    if term_id: charges=charges.filter(term_id=term_id)
    page_obj = Paginator(charges, 30).get_page(request.GET.get('page'))
    rows=[]
    for charge in page_obj.object_list:
        paid=allocated_to_charge(charge); rows.append({'charge':charge,'paid':paid,'balance':max(charge.amount-paid,ZERO)})
    return render(request,'school/fee_charge_list.html',{'rows':rows,'page_obj':page_obj,'classes':ClassLevel.objects.order_by('name'),'terms':Term.objects.select_related('academic_year').order_by('-start_date'),'query':query,'selected_class':class_id,'selected_term':term_id})


@finance_access_required
def payment_create(request):
    form = PaymentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            payment = form.save(commit=False)
            payment.receipt_number = make_receipt_number()
            payment.received_by = request.user
            payment.save()
            from .gl_services import post_payment
            post_payment(payment, request.user)
            unallocated = allocate_payment_oldest_first(payment)
            AuditEvent.objects.create(user=request.user, action='RECEIVE_PAYMENT', model_name='Payment', object_reference=payment.receipt_number, details=f'Received KSh {payment.amount}; unallocated KSh {unallocated:.2f}')
        if unallocated > ZERO:
            messages.warning(request, f'Payment recorded. KSh {unallocated:,.2f} remains unallocated as credit because the matching term has no further unpaid charges.')
        else:
            messages.success(request, 'Payment recorded and allocated against the oldest outstanding charges. Receipt is ready to print.')
        return redirect('payment_receipt', pk=payment.pk)
    return render(request,'school/payment_form.html',{'form':form})


@finance_access_required
def payment_list(request):
    payments=Payment.objects.select_related('student','term','received_by').order_by('-payment_date','-pk')
    query=request.GET.get('q','').strip(); method=request.GET.get('method','').strip(); start=parse_date(request.GET.get('start','')) if request.GET.get('start') else None; end=parse_date(request.GET.get('end','')) if request.GET.get('end') else None
    if query: payments=payments.filter(Q(receipt_number__icontains=query)|Q(student__admission_number__icontains=query)|Q(student__first_name__icontains=query)|Q(student__last_name__icontains=query)|Q(reference__icontains=query))
    if method: payments=payments.filter(method=method)
    if start: payments=payments.filter(payment_date__gte=start)
    if end: payments=payments.filter(payment_date__lte=end)
    page_obj=Paginator(payments,30).get_page(request.GET.get('page'))
    rows=[{'payment':p,'allocated':allocated_from_payment(p),'unallocated':max(p.amount-allocated_from_payment(p),ZERO)} for p in page_obj.object_list]
    total=money(payments.filter(status='ACTIVE').aggregate(v=Sum('amount'))['v'])
    return render(request,'school/payment_list.html',{'rows':rows,'page_obj':page_obj,'query':query,'method':method,'start':request.GET.get('start',''),'end':request.GET.get('end',''),'total':total,'methods':Payment.METHOD})


@finance_access_required
def payment_receipt(request, pk):
    payment=get_object_or_404(Payment.objects.select_related('student','term','received_by','student__class_level','student__stream').prefetch_related('allocations__charge__fee_item'),pk=pk)
    profile=get_current_school()
    return render(request,'school/payment_receipt.html',{'payment':payment,'profile':profile,'allocated':allocated_from_payment(payment),'unallocated':max(payment.amount-allocated_from_payment(payment),ZERO),'can_reverse': request.user.is_superuser or request_has_permission(request, 'finance.manage')})


@finance_access_required
def payment_allocate(request, pk):
    payment=get_object_or_404(Payment.objects.select_related('student','term'),pk=pk)
    if payment.status != 'ACTIVE':
        messages.error(request, 'A reversed receipt cannot be allocated. Record a new valid receipt if appropriate.')
        return redirect('payment_receipt', pk=pk)
    form=AllocationForm(request.POST or None,payment=payment)
    remaining=max(payment.amount-allocated_from_payment(payment),ZERO)
    if request.method=='POST' and form.is_valid():
        allocation=form.save(commit=False); allocation.payment=payment
        with transaction.atomic():
            allocation.full_clean()
            allocation.save()
            AuditEvent.objects.create(user=request.user,action='ALLOCATE_PAYMENT',model_name='Payment',object_reference=payment.receipt_number,details=f'Allocated KSh {allocation.amount} to charge {allocation.charge_id}')
        messages.success(request,'Receipt allocation saved.')
        return redirect('payment_allocate',pk=pk)
    allocations=payment.allocations.select_related('charge','charge__fee_item').all()
    return render(request,'school/payment_allocate.html',{'payment':payment,'form':form,'remaining':remaining,'allocations':allocations})


@finance_access_required
def student_statement(request, pk):
    student=get_object_or_404(Student.objects.select_related('class_level','stream').prefetch_related('guardians'),pk=pk)
    charges=list(student.fee_charges.select_related('fee_item','academic_year','term').order_by('created_at','pk'))
    payments=list(student.payments.filter(status='ACTIVE').select_related('term','received_by').order_by('payment_date','pk'))
    events=[]
    for c in charges: events.append({'date':c.created_at.date(),'sort':c.created_at,'kind':'charge','label':f'{c.fee_item.name} — {c.term}','reference':f'CHG-{c.pk}','debit':c.amount,'credit':ZERO,'obj':c})
    for p in payments: events.append({'date':p.payment_date,'sort':timezone.make_aware(__import__('datetime').datetime.combine(p.payment_date,__import__('datetime').time.min)) if timezone.is_naive(p.created_at) else p.created_at,'kind':'payment','label':f'Payment ({p.get_method_display()})','reference':p.receipt_number,'debit':ZERO,'credit':p.amount,'obj':p})
    events.sort(key=lambda e:(e['date'],0 if e['kind']=='charge' else 1,e['sort']))
    running=ZERO
    for event in events:
        running += event['debit'] - event['credit']; event['running_balance']=running
    total_charges=sum((c.amount for c in charges),ZERO); total_payments=sum((p.amount for p in payments),ZERO)
    profile=get_current_school()
    return render(request,'school/student_statement.html',{'account':funds.account(student),'student':student,'events':events,'total_charges':total_charges,'total_payments':total_payments,'balance':total_charges-total_payments,'profile':profile,'charges':charges,'payments':payments})


@finance_access_required
def arrears_report(request):
    students=Student.objects.filter(status='ACTIVE').select_related('class_level','stream').order_by('class_level__name','last_name','first_name')
    class_id=request.GET.get('class','').strip(); term_id=request.GET.get('term','').strip(); query=request.GET.get('q','').strip()
    if class_id: students=students.filter(class_level_id=class_id)
    if query: students=students.filter(Q(admission_number__icontains=query)|Q(first_name__icontains=query)|Q(last_name__icontains=query))
    rows=[]; grand_due=ZERO; grand_paid=ZERO
    fund=request.GET.get('fund') if request.GET.get('fund') in ('transport','others') else 'fees'
    accounts=funds.balances([s.pk for s in students], term_id or None)
    for student in students:
        a=accounts[student.pk][fund]
        if a['balance']>ZERO:
            rows.append({'student':student,'charged':a['charged'],'paid':a['paid'],'due':a['balance']})
            grand_due += a['balance']; grand_paid += a['paid']
    if request.GET.get('format')=='csv':
        import csv
        response=HttpResponse(content_type='text/csv; charset=utf-8'); response['Content-Disposition']='attachment; filename="fees_arrears_report.csv"'
        writer=csv.writer(response); writer.writerow(['Admission number','Student','Class','Stream','Charges KES','Payments KES','Balance KES'])
        for r in rows: writer.writerow([r['student'].admission_number,r['student'].full_name,r['student'].class_level.name,r['student'].stream.name if r['student'].stream else '',f"{r['charged']:.2f}",f"{r['paid']:.2f}",f"{r['due']:.2f}"])
        writer.writerow(['TOTAL','','','','','',f'{grand_due:.2f}']); return response
    return render(request,'school/arrears_report.html',{'rows':rows,'classes':ClassLevel.objects.order_by('name'),'terms':Term.objects.select_related('academic_year').order_by('-start_date'),'selected_class':class_id,'selected_term':term_id,'query':query,'grand_due':grand_due,'grand_paid':grand_paid,'count':len(rows),'fund':fund})


@finance_access_required
def finance_reconciliation(request):
    start=parse_date(request.GET.get('start','')) if request.GET.get('start') else None
    end=parse_date(request.GET.get('end','')) if request.GET.get('end') else None
    payments=Payment.objects.filter(status='ACTIVE').select_related('student','term','received_by').order_by('payment_date','receipt_number')
    if start: payments=payments.filter(payment_date__gte=start)
    if end: payments=payments.filter(payment_date__lte=end)
    gross=money(payments.aggregate(v=Sum('amount'))['v'])
    allocated=money(PaymentAllocation.objects.filter(payment__in=payments, payment__status='ACTIVE').aggregate(v=Sum('amount'))['v'])
    unallocated=max(gross-allocated,ZERO)
    charge_qs=FeeCharge.objects.all()
    if start: charge_qs=charge_qs.filter(created_at__date__gte=start)
    if end: charge_qs=charge_qs.filter(created_at__date__lte=end)
    charges=money(charge_qs.aggregate(v=Sum('amount'))['v'])
    rows=[]
    for p in payments:
        p_allocated=allocated_from_payment(p)
        rows.append({'payment':p,'allocated':p_allocated,'unallocated':max(p.amount-p_allocated,ZERO)})
    mismatch = gross - allocated - unallocated
    return render(request,'school/finance_reconciliation.html',{'rows':rows,'start':request.GET.get('start',''),'end':request.GET.get('end',''),'gross':gross,'allocated':allocated,'unallocated':unallocated,'charges':charges,'payment_count':payments.count(),'mismatch':mismatch})


@finance_access_required
def expense_list(request):
    expenses = Expense.objects.select_related('recorded_by', 'vehicle').order_by('-date', '-pk')
    start = parse_date(request.GET.get('start', '')) if request.GET.get('start') else None
    end = parse_date(request.GET.get('end', '')) if request.GET.get('end') else None
    category = request.GET.get('category', '').strip()
    if start: expenses = expenses.filter(date__gte=start)
    if end: expenses = expenses.filter(date__lte=end)
    if category: expenses = expenses.filter(category__icontains=category)
    total = money(expenses.aggregate(v=Sum('amount'))['v'])
    if request.GET.get('format') == 'csv':
        import csv
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="school_expenses.csv"'
        writer = csv.writer(response); writer.writerow(['Date','Category','Description','Reference','Amount KES','Recorded by'])
        for e in expenses: writer.writerow([e.date, e.category, e.description, e.reference, f'{e.amount:.2f}', e.recorded_by.get_username() if e.recorded_by else ''])
        return response
    return render(request, 'school/expense_list.html', {'expenses': expenses, 'total': total, 'start': request.GET.get('start',''), 'end': request.GET.get('end',''), 'category': category})

@finance_access_required
def expense_create(request):
    form = ExpenseForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        expense = form.save(commit=False); expense.recorded_by = request.user; expense.save()
        from .gl_services import post_expense
        post_expense(expense, request.user)
        AuditEvent.objects.create(user=request.user, action='RECORD_EXPENSE', model_name='Expense', object_reference=str(expense.pk), details=f'{expense.category}: KSh {expense.amount:.2f}; {expense.description}')
        messages.success(request, 'Expense recorded in the cashbook.')
        return redirect('expense_list')
    return render(request, 'school/expense_form.html', {'form': form})

@finance_access_required
def cashbook(request):
    start = parse_date(request.GET.get('start','')) if request.GET.get('start') else None
    end = parse_date(request.GET.get('end','')) if request.GET.get('end') else None
    transactions = []
    receipts = Payment.objects.filter(status='ACTIVE').select_related('student').order_by('payment_date','pk')
    expenses = Expense.objects.all().order_by('date','pk')
    adjustments = CashbookAdjustment.objects.all().order_by('date','pk')
    petty_cash = PettyCashTransaction.objects.filter(approved=True).order_by('date','pk')
    if start:
        receipts = receipts.filter(payment_date__gte=start); expenses = expenses.filter(date__gte=start); adjustments = adjustments.filter(date__gte=start); petty_cash = petty_cash.filter(date__gte=start)
    if end:
        receipts = receipts.filter(payment_date__lte=end); expenses = expenses.filter(date__lte=end); adjustments = adjustments.filter(date__lte=end); petty_cash = petty_cash.filter(date__lte=end)
    for p in receipts:
        transactions.append({'date': p.payment_date, 'type': 'Receipt', 'reference': p.receipt_number, 'description': f'{p.student.full_name} — {p.get_method_display()}', 'money_in': p.amount, 'money_out': ZERO, 'sort': f'1-{p.pk}'})
    for e in expenses:
        transactions.append({'date': e.date, 'type': 'Expense', 'reference': e.reference or f'EXP-{e.pk}', 'description': f'{e.category} — {e.description}', 'money_in': ZERO, 'money_out': e.amount, 'sort': f'2-{e.pk}'})
    for a in adjustments:
        is_in = a.direction == 'IN'
        transactions.append({'date': a.date, 'type': f'Adjustment ({a.get_direction_display()})', 'reference': a.reference or f'ADJ-{a.pk}', 'description': a.description, 'money_in': a.amount if is_in else ZERO, 'money_out': ZERO if is_in else a.amount, 'sort': f'3-{a.pk}'})
    for pc in petty_cash:
        is_in = pc.direction == 'IN'
        transactions.append({'date': pc.date, 'type': f'Petty cash ({pc.get_direction_display()})', 'reference': pc.receipt_or_voucher or f'PC-{pc.pk}', 'description': f'{pc.category} — {pc.description}', 'money_in': pc.amount if is_in else ZERO, 'money_out': ZERO if is_in else pc.amount, 'sort': f'4-{pc.pk}'})
    transactions.sort(key=lambda x: (x['date'], x['sort']))
    running = ZERO; total_in = ZERO; total_out = ZERO
    for row in transactions:
        total_in += row['money_in']; total_out += row['money_out']; running += row['money_in'] - row['money_out']; row['balance'] = running
    if request.GET.get('format') == 'csv':
        import csv
        response = HttpResponse(content_type='text/csv; charset=utf-8'); response['Content-Disposition'] = 'attachment; filename="school_cashbook.csv"'
        writer = csv.writer(response); writer.writerow(['Date','Type','Reference','Description','Money in KES','Money out KES','Running balance KES'])
        for r in transactions: writer.writerow([r['date'],r['type'],r['reference'],r['description'],f"{r['money_in']:.2f}",f"{r['money_out']:.2f}",f"{r['balance']:.2f}"])
        return response
    return render(request, 'school/cashbook.html', {'transactions': transactions, 'total_in': total_in, 'total_out': total_out, 'net': total_in-total_out, 'start': request.GET.get('start',''), 'end': request.GET.get('end',''), 'manager_allowed': request.user.is_superuser or request_has_permission(request, 'finance.manage'), 'adjustment_form': CashbookAdjustmentForm()})

@finance_manager_required
@require_POST
def cashbook_adjustment_create(request):
    form = CashbookAdjustmentForm(request.POST)
    if form.is_valid():
        entry = form.save(commit=False); entry.recorded_by = request.user; entry.approved_by = request.user; entry.save()
        from .gl_services import post_cashbook_adjustment
        post_cashbook_adjustment(entry, request.user)
        AuditEvent.objects.create(user=request.user, action='CASHBOOK_ADJUSTMENT', model_name='CashbookAdjustment', object_reference=str(entry.pk), details=f'{entry.direction} KSh {entry.amount:.2f}: {entry.description}')
        messages.success(request, 'Cashbook adjustment recorded and approved.')
    else:
        messages.error(request, 'Could not save adjustment. Check the date, amount and description.')
    return redirect('cashbook')

@finance_manager_required
@require_POST
def payment_reverse(request, pk):
    reason = request.POST.get('reason', '').strip()
    if len(reason) < 10:
        messages.error(request, 'Enter a clear reversal reason of at least 10 characters.')
        return redirect('payment_receipt', pk=pk)
    with transaction.atomic():
        payment = get_object_or_404(Payment.objects.select_for_update(), pk=pk)
        if payment.status == 'REVERSED':
            messages.warning(request, 'This receipt has already been reversed.')
            return redirect('payment_receipt', pk=pk)
        payment.status = 'REVERSED'; payment.reversed_at = timezone.now(); payment.reversed_by = request.user; payment.reversal_reason = reason
        payment.save(update_fields=['status','reversed_at','reversed_by','reversal_reason','updated_at'])
        from .gl_services import reverse_payment
        reverse_payment(payment, request.user)
        AuditEvent.objects.create(user=request.user, action='REVERSE_RECEIPT', model_name='Payment', object_reference=payment.receipt_number, details=f'Reversed KSh {payment.amount:.2f}. Reason: {reason}')
    messages.success(request, f'Receipt {payment.receipt_number} has been reversed. The original record is retained for audit; issue a new receipt for any corrected payment.')
    return redirect('payment_receipt', pk=pk)
