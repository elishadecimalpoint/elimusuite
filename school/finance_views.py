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

from .models import (FeeStructure, FeeStructureLine, FeeItem, FeeCharge, Payment,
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
    """Allocate a new receipt against the student's oldest unpaid charges in the same term."""
    remaining = payment.amount
    charges = FeeCharge.objects.filter(student=payment.student, term=payment.term).select_related('fee_item').order_by('due_date', 'created_at', 'pk')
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
    context = {
        'charge_total': charge_total, 'receipt_total': receipt_total, 'allocated_total': allocated_total,
        'outstanding': outstanding, 'unallocated': unallocated,
        'student_debtors': Student.objects.filter(status='ACTIVE').count(),
        'recent_payments': recent_payments, 'recent_charges': recent_charges, 'by_method': by_method,
        'structure_count': FeeStructure.objects.count(), 'today': today,
        'recent_payment_count': Payment.objects.filter(status='ACTIVE', payment_date=today).count(),
        'today_collected': money(Payment.objects.filter(status='ACTIVE', payment_date=today).aggregate(v=Sum('amount'))['v']),
    }
    return render(request, 'school/finance_dashboard.html', context)


@finance_access_required
def fee_structure_list(request):
    structures = FeeStructure.objects.select_related('class_level','academic_year','term').prefetch_related('lines__fee_item').annotate(line_count=Count('lines')).order_by('-academic_year__start_date','class_level__name')
    return render(request, 'school/fee_structure_list.html', {'structures': structures})


@finance_access_required
def fee_structure_create(request):
    form = FeeStructureForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        structure = form.save()
        AuditEvent.objects.create(user=request.user, action='CREATE', model_name='FeeStructure', object_reference=str(structure.pk), details=f'Created fee structure {structure.name}')
        messages.success(request, 'Fee structure created. Add its fee items and amounts next.')
        return redirect('fee_structure_detail', pk=structure.pk)
    return render(request, 'school/fee_structure_form.html', {'form': form, 'heading': 'Create fee structure'})


@finance_access_required
def fee_structure_detail(request, pk):
    structure = get_object_or_404(FeeStructure.objects.select_related('class_level','academic_year','term').prefetch_related('lines__fee_item'), pk=pk)
    form = FeeStructureLineForm(request.POST or None)
    if request.method == 'POST' and 'add_line' in request.POST and form.is_valid():
        line = form.save(commit=False); line.structure = structure
        try:
            line.save()
            messages.success(request, f'{line.fee_item.name} was added to this fee structure.')
            return redirect('fee_structure_detail', pk=pk)
        except Exception:
            form.add_error('fee_item', 'This fee item may already exist in this structure. Check the items below.')
    return render(request, 'school/fee_structure_detail.html', {'structure': structure, 'form': form, 'lines': structure.lines.select_related('fee_item').all(), 'total': structure.total_amount})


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
            for line in structure.lines.select_related('fee_item').all():
                _, was_created = FeeCharge.objects.get_or_create(
                    student=student, academic_year=structure.academic_year, term=structure.term,
                    fee_item=line.fee_item,
                    defaults={'amount': line.amount, 'due_date': line.due_date, 'notes': f'Applied from fee structure: {structure.name}'})
                if was_created:
                    created += 1
                    from .gl_services import post_fee_charge
                    post_fee_charge(_, request.user)
                else: skipped += 1
    AuditEvent.objects.create(user=request.user, action='APPLY_FEE_STRUCTURE', model_name='FeeStructure', object_reference=str(structure.pk), details=f'Created {created} charges; skipped {skipped} existing charges')
    messages.success(request, f'Applied fee structure: {created} charge(s) created; {skipped} existing charge(s) skipped to avoid duplicates.')
    return redirect('fee_structure_detail', pk=pk)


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
    return render(request,'school/student_statement.html',{'student':student,'events':events,'total_charges':total_charges,'total_payments':total_payments,'balance':total_charges-total_payments,'profile':profile,'charges':charges,'payments':payments})


@finance_access_required
def arrears_report(request):
    students=Student.objects.filter(status='ACTIVE').select_related('class_level','stream').order_by('class_level__name','last_name','first_name')
    class_id=request.GET.get('class','').strip(); term_id=request.GET.get('term','').strip(); query=request.GET.get('q','').strip()
    if class_id: students=students.filter(class_level_id=class_id)
    if query: students=students.filter(Q(admission_number__icontains=query)|Q(first_name__icontains=query)|Q(last_name__icontains=query))
    rows=[]; grand_due=ZERO; grand_paid=ZERO
    for student in students:
        charges=student.fee_charges.all()
        if term_id:
            charges=charges.filter(term_id=term_id)
        charged=money(charges.aggregate(v=Sum('amount'))['v'])
        paid=money(PaymentAllocation.objects.filter(charge__in=charges, payment__status='ACTIVE').aggregate(v=Sum('amount'))['v'])
        due=charged-paid
        if due>ZERO:
            rows.append({'student':student,'charged':charged,'paid':paid,'due':due})
            grand_due += due; grand_paid += paid
    if request.GET.get('format')=='csv':
        import csv
        response=HttpResponse(content_type='text/csv; charset=utf-8'); response['Content-Disposition']='attachment; filename="fees_arrears_report.csv"'
        writer=csv.writer(response); writer.writerow(['Admission number','Student','Class','Stream','Charges KES','Payments KES','Balance KES'])
        for r in rows: writer.writerow([r['student'].admission_number,r['student'].full_name,r['student'].class_level.name,r['student'].stream.name if r['student'].stream else '',f"{r['charged']:.2f}",f"{r['paid']:.2f}",f"{r['due']:.2f}"])
        writer.writerow(['TOTAL','','','','','',f'{grand_due:.2f}']); return response
    return render(request,'school/arrears_report.html',{'rows':rows,'classes':ClassLevel.objects.order_by('name'),'terms':Term.objects.select_related('academic_year').order_by('-start_date'),'selected_class':class_id,'selected_term':term_id,'query':query,'grand_due':grand_due,'grand_paid':grand_paid,'count':len(rows)})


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
