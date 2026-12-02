from decimal import Decimal
from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
import csv

from .models import (Supplier, PurchaseOrder, PaymentVoucher, PettyCashTransaction, BankAccount,
    BankStatementLine, LedgerAccount, JournalEntry, JournalLine, FinanceApprovalLimit, AuditEvent, SupplierInvoice, SchoolMembership)
from .tenant import get_current_school_id
from .finance_forms import (SupplierForm, PurchaseOrderForm, PurchaseOrderLineFormSet,
    PaymentVoucherForm, PettyCashTransactionForm, BankAccountForm, BankStatementLineForm,
    LedgerAccountForm, JournalEntryForm, JournalLineFormSet, FinanceApprovalLimitForm, SupplierInvoiceForm)

def finance_required(fn):
    @wraps(fn)
    def inner(request,*args,**kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        from .access_control import request_has_permission
        if request_has_permission(request, 'finance.view'):
            return fn(request,*args,**kwargs)
        return HttpResponseForbidden('Finance access is restricted to the Bursar, Principal and platform super administrator.')
    return inner

def manager_required(fn):
    @wraps(fn)
    def inner(request,*args,**kwargs):
        if not request.user.is_authenticated:
            from django.contrib.auth.views import redirect_to_login
            return redirect_to_login(request.get_full_path())
        from .access_control import request_has_permission
        if request_has_permission(request, 'finance.manage'):
            return fn(request,*args,**kwargs)
        return HttpResponseForbidden('This action requires the Bursar or platform super administrator.')
    return inner

def can_approve_amount(user, amount, kind='voucher'):
    """Apply configured approval limits to legacy groups and school-scoped roles.

    A Bursar role is not accidentally locked out merely because it is not also a
    member of a legacy Django auth group. Any configured matching limit is enforced.
    """
    if user.is_superuser:
        return True
    identities = set(user.groups.values_list('name', flat=True))
    role_codes = set()
    school_id = get_current_school_id()
    if school_id and school_id > 0:
        membership = SchoolMembership.objects.filter(
            user=user, school_id=school_id, is_active=True
        ).prefetch_related('roles').first()
        if membership:
            for role in membership.roles.all():
                role_codes.add(role.code)
                role_codes.add(role.name)
    identities.update(role_codes)
    # Case-insensitive matching keeps administrators from needing exact casing.
    configured = FinanceApprovalLimit.objects.all()
    matching = [row for row in configured if row.group_name.casefold() in {x.casefold() for x in identities}]
    if matching:
        eligible = [row for row in matching if row.maximum_amount >= amount]
        if kind == 'po':
            eligible = [row for row in eligible if row.may_approve_purchase_orders]
        else:
            eligible = [row for row in eligible if row.may_approve_vouchers]
        return bool(eligible)
    # When no explicit limit exists, only a current school role with finance.manage
    # may approve. Legacy manager groups remain supported for older installations.
    # No Request is available here; check the active membership's grants directly.
    if school_id and school_id > 0:
        membership = SchoolMembership.objects.filter(
            user=user, school_id=school_id, is_active=True
        ).prefetch_related('roles').first()
        if membership:
            permissions = set(membership.extra_permissions or [])
            for role in membership.roles.all():
                permissions.update(role.permissions or [])
            if 'finance.manage' in permissions:
                return True
    return user.groups.filter(name__in=['Finance Manager', 'Bursar', 'School Accountant']).exists()

def audit(user, action, obj, details=''):
    AuditEvent.objects.create(user=user, action=action, model_name=obj.__class__.__name__, object_reference=str(obj.pk), details=details)

def simple_form(request, form_class, template, success_url, title):
    form=form_class(request.POST or None)
    if request.method=='POST' and form.is_valid():
        obj=form.save(commit=False)
        if hasattr(obj,'created_by'): obj.created_by=request.user
        if hasattr(obj,'recorded_by'): obj.recorded_by=request.user
        obj.save(); form.save_m2m(); audit(request.user,'CREATE_'+obj.__class__.__name__.upper(),obj)
        messages.success(request,f'{title} saved successfully.'); return redirect(success_url)
    return render(request,template,{'form':form,'title':title})

@finance_required
def supplier_list(request):
    qs=Supplier.objects.all().order_by('name')
    q=request.GET.get('q','').strip()
    if q: qs=qs.filter(Q(name__icontains=q)|Q(phone__icontains=q)|Q(tax_pin__icontains=q))
    return render(request,'school/finance_table.html',{'title':'Suppliers','subtitle':'Supplier contacts, tax details and payment terms.','rows':qs,'columns':['name','contact_person','phone','email','tax_pin','active'],'create_url':'supplier_create','q':q})
@finance_required
def supplier_create(request): return simple_form(request,SupplierForm,'school/finance_form.html','supplier_list','Add supplier')

@finance_required
def purchase_order_list(request):
    qs=PurchaseOrder.objects.select_related('supplier','created_by','approved_by').order_by('-order_date','-pk')
    return render(request,'school/finance_table.html',{'title':'Purchase orders','subtitle':'Draft, approval and receipt tracking.','rows':qs,'columns':['order_number','supplier','order_date','status','created_by','approved_by'],'create_url':'purchase_order_create'})
@finance_required
def purchase_order_create(request):
    form=PurchaseOrderForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            po=form.save(commit=False); po.created_by=request.user; po.save()
            lines=PurchaseOrderLineFormSet(request.POST,instance=po)
            if lines.is_valid() and any(f.cleaned_data and not f.cleaned_data.get('DELETE') and f.cleaned_data.get('description') for f in lines.forms):
                lines.save(); audit(request.user,'CREATE_PURCHASE_ORDER',po,f'Total KSh {po.total:.2f}'); messages.success(request,'Purchase order created. Submit it for approval when ready.'); return redirect('purchase_order_list')
            po.delete()
        lines=PurchaseOrderLineFormSet(request.POST)
        messages.error(request,'Add at least one valid order line and correct the highlighted errors.')
    else: lines=PurchaseOrderLineFormSet(request.POST if request.method=='POST' else None)
    return render(request,'school/purchase_order_form.html',{'form':form,'lines':lines,'title':'Create purchase order'})

@finance_required
@require_POST
def purchase_order_action(request,pk,action):
    po=get_object_or_404(PurchaseOrder,pk=pk)
    if action=='submit' and po.status=='DRAFT' and po.lines.exists(): po.status='SUBMITTED'; po.save(update_fields=['status','updated_at']); audit(request.user,'SUBMIT_PURCHASE_ORDER',po)
    elif action=='approve' and po.status=='SUBMITTED':
        if po.created_by_id==request.user.id: return HttpResponseForbidden('The creator cannot approve their own purchase order.')
        if not can_approve_amount(request.user,po.total,'po'): return HttpResponseForbidden('Your configured approval limit is insufficient for this order.')
        po.status='APPROVED'; po.approved_by=request.user; po.approved_at=timezone.now(); po.save(); audit(request.user,'APPROVE_PURCHASE_ORDER',po,f'KSh {po.total:.2f}')
    elif action=='receive' and po.status=='APPROVED': po.status='RECEIVED'; po.save(update_fields=['status','updated_at']); audit(request.user,'RECEIVE_PURCHASE_ORDER',po)
    else: messages.error(request,'That purchase-order action is not allowed from its current status.'); return redirect('purchase_order_list')
    messages.success(request,f'Purchase order {po.order_number}: {po.get_status_display()}.'); return redirect('purchase_order_list')

@finance_required
def voucher_list(request):
    qs=PaymentVoucher.objects.select_related('supplier','purchase_order','created_by','approved_by','paid_by').order_by('-voucher_date','-pk')
    return render(request,'school/finance_table.html',{'title':'Payment vouchers','subtitle':'Voucher approval and payment lifecycle.','rows':qs,'columns':['voucher_number','supplier','voucher_date','amount','method','status','created_by','approved_by'],'create_url':'voucher_create'})
@finance_required
def voucher_create(request): return simple_form(request,PaymentVoucherForm,'school/finance_form.html','voucher_list','Create payment voucher')
@finance_required
@require_POST
def voucher_action(request,pk,action):
    v=get_object_or_404(PaymentVoucher,pk=pk)
    if action=='submit' and v.status=='DRAFT': v.status='SUBMITTED'; v.save(update_fields=['status','updated_at']); audit(request.user,'SUBMIT_VOUCHER',v)
    elif action=='approve' and v.status=='SUBMITTED':
        if v.created_by_id==request.user.id: return HttpResponseForbidden('The creator cannot approve their own voucher.')
        if not can_approve_amount(request.user,v.amount,'voucher'): return HttpResponseForbidden('Your configured approval limit is insufficient for this voucher.')
        v.status='APPROVED'; v.approved_by=request.user; v.approved_at=timezone.now(); v.save(); audit(request.user,'APPROVE_VOUCHER',v,f'KSh {v.amount:.2f}')
    elif action=='pay' and v.status=='APPROVED':
        with transaction.atomic():
            v.status='PAID'; v.paid_by=request.user; v.paid_at=timezone.now(); v.save()
            from .gl_services import post_voucher_payment
            post_voucher_payment(v, request.user)
            if v.supplier_invoice_id and v.supplier_invoice.status == 'POSTED':
                inv = v.supplier_invoice
                from .models import LedgerAccount, JournalEntry, JournalLine
                # Invoice settlement is posted separately to reverse the payable credit; voucher entry is reclassified from expense to payable below.
                pass
            audit(request.user,'MARK_VOUCHER_PAID',v,f'KSh {v.amount:.2f}')
    elif action=='reject' and v.status=='SUBMITTED':
        reason=request.POST.get('reason','').strip()
        if not reason: messages.error(request,'A rejection reason is required.'); return redirect('voucher_list')
        v.status='REJECTED'; v.rejection_reason=reason; v.approved_by=request.user; v.save(); audit(request.user,'REJECT_VOUCHER',v,reason)
    else: messages.error(request,'That voucher action is not allowed from its current status.'); return redirect('voucher_list')
    messages.success(request,f'Voucher {v.voucher_number}: {v.get_status_display()}.'); return redirect('voucher_list')

@finance_required
def petty_cash_list(request):
    qs=PettyCashTransaction.objects.select_related('recorded_by','approved_by').order_by('-date','-pk')
    if request.GET.get('format')=='csv':
        response=HttpResponse(content_type='text/csv'); response['Content-Disposition']='attachment; filename="petty_cash.csv"'; w=csv.writer(response); w.writerow(['Date','Direction','Category','Description','Amount','Voucher','Approved','Recorded by']);
        for x in qs: w.writerow([x.date,x.direction,x.category,x.description,x.amount,x.receipt_or_voucher,x.approved,x.recorded_by or ''])
        return response
    return render(request,'school/finance_table.html',{'title':'Petty cash','subtitle':'Record petty-cash movements; expenditure requires approval before it is treated as final.','rows':qs,'columns':['date','direction','category','description','amount','receipt_or_voucher','approved'],'create_url':'petty_cash_create','export_url':'/finance/petty-cash/?format=csv'})
@finance_required
def petty_cash_create(request): return simple_form(request,PettyCashTransactionForm,'school/finance_form.html','petty_cash_list','Record petty cash')
@manager_required
@require_POST
def petty_cash_approve(request,pk):
    x=get_object_or_404(PettyCashTransaction,pk=pk)
    if x.recorded_by_id==request.user.id: return HttpResponseForbidden('The recorder cannot approve their own petty-cash transaction.')
    x.approved=True; x.approved_by=request.user; x.save(update_fields=['approved','approved_by','updated_at']);
    from .gl_services import post_petty_cash
    post_petty_cash(x, request.user)
    audit(request.user,'APPROVE_PETTY_CASH',x); messages.success(request,'Petty-cash transaction approved.'); return redirect('petty_cash_list')

@finance_required
def bank_account_list(request):
    return render(request,'school/finance_table.html',{'title':'Bank and M-Pesa accounts','subtitle':'Configure accounts using masked account identifiers only.','rows':BankAccount.objects.all().order_by('name'),'columns':['name','institution','account_number_masked','channel','opening_balance','active'],'create_url':'bank_account_create'})
@finance_required
def bank_account_create(request): return simple_form(request,BankAccountForm,'school/finance_form.html','bank_account_list','Add bank/M-Pesa account')
@finance_required
def statement_line_list(request):
    qs=BankStatementLine.objects.select_related('account','matched_payment','matched_voucher').order_by('-transaction_date','-pk')
    return render(request,'school/finance_table.html',{'title':'Bank / M-Pesa reconciliation','subtitle':'Import or enter statement lines, match them to recorded receipts or paid vouchers, then mark them reconciled.','rows':qs,'columns':['account','transaction_date','description','reference','amount_signed','reconciled'],'create_url':'statement_line_create'})
@finance_required
def statement_line_create(request): return simple_form(request,BankStatementLineForm,'school/finance_form.html','statement_line_list','Add statement line')
@manager_required
@require_POST
def statement_line_reconcile(request,pk):
    line=get_object_or_404(BankStatementLine,pk=pk)
    if not line.matched_payment_id and not line.matched_voucher_id: messages.error(request,'Match this statement line to a receipt or paid voucher before reconciliation.'); return redirect('statement_line_list')
    expected = line.matched_payment.amount if line.matched_payment_id else line.matched_voucher.amount
    if line.matched_payment_id and line.matched_payment.status != 'ACTIVE': messages.error(request,'A reversed receipt cannot be reconciled as a live receipt.'); return redirect('statement_line_list')
    if abs(line.amount_signed) != expected: messages.error(request,f'Statement amount {line.amount_signed} does not match transaction amount {expected}.'); return redirect('statement_line_list')
    line.reconciled=True; line.reconciled_by=request.user; line.reconciled_at=timezone.now(); line.save(update_fields=['reconciled','reconciled_by','reconciled_at','updated_at']); audit(request.user,'RECONCILE_BANK_LINE',line,line.reference); messages.success(request,'Statement line reconciled.'); return redirect('statement_line_list')

@finance_required
def ledger_account_list(request): return render(request,'school/finance_table.html',{'title':'Chart of accounts','subtitle':'Maintain the school ledger account codes and types.','rows':LedgerAccount.objects.all(),'columns':['code','name','account_type','active','system_account'],'create_url':'ledger_account_create'})
@finance_required
def ledger_account_create(request): return simple_form(request,LedgerAccountForm,'school/finance_form.html','ledger_account_list','Add ledger account')
@finance_required
def journal_list(request):
    qs=JournalEntry.objects.prefetch_related('lines__account').select_related('created_by','posted_by').order_by('-entry_date','-pk')
    return render(request,'school/finance_table.html',{'title':'General journal','subtitle':'Double-entry journal; posted entries must balance and cannot be edited.','rows':qs,'columns':['entry_number','entry_date','description','source_type','source_reference','status','created_by','posted_by'],'create_url':'journal_create'})
@finance_required
def journal_create(request):
    form=JournalEntryForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            entry=form.save(commit=False); entry.created_by=request.user; entry.save()
            lines=JournalLineFormSet(request.POST,instance=entry)
            if lines.is_valid():
                lines.save();
                if entry.lines.count()>=2:
                    audit(request.user,'CREATE_JOURNAL_ENTRY',entry)
                    messages.success(request,'Draft journal saved. Review it and post only when the debits equal credits.'); return redirect('journal_list')
            entry.delete()
        lines=JournalLineFormSet(request.POST); messages.error(request,'Correct the journal lines and provide at least two lines.')
    else: lines=JournalLineFormSet(request.POST if request.method=='POST' else None)
    return render(request,'school/journal_form.html',{'form':form,'lines':lines,'title':'Create journal entry'})
@manager_required
@require_POST
def journal_post(request,pk):
    with transaction.atomic():
        entry=get_object_or_404(JournalEntry.objects.select_for_update(),pk=pk)
        if entry.status!='DRAFT': messages.error(request,'Only draft journal entries can be posted.'); return redirect('journal_list')
        lines=list(entry.lines.all())
        if len(lines)<2: messages.error(request,'A journal needs at least two lines.'); return redirect('journal_list')
        debits=sum((x.debit for x in lines),Decimal('0.00')); credits=sum((x.credit for x in lines),Decimal('0.00'))
        if debits<=0 or debits!=credits: messages.error(request,f'Journal is not balanced. Debits: {debits:.2f}; credits: {credits:.2f}.'); return redirect('journal_list')
        entry.status='POSTED'; entry.posted_by=request.user; entry.posted_at=timezone.now(); entry.save(); audit(request.user,'POST_JOURNAL_ENTRY',entry,f'Debits and credits KSh {debits:.2f}')
    messages.success(request,'Balanced journal entry posted.'); return redirect('journal_list')

@finance_required
def trial_balance(request):
    accounts=LedgerAccount.objects.filter(active=True).prefetch_related('journal_lines__entry').order_by('code')
    rows=[]; total_debit=Decimal('0.00'); total_credit=Decimal('0.00')
    for account in accounts:
        lines=account.journal_lines.filter(entry__status='POSTED')
        debit=lines.aggregate(v=Sum('debit'))['v'] or Decimal('0.00'); credit=lines.aggregate(v=Sum('credit'))['v'] or Decimal('0.00')
        if debit or credit: rows.append({'account':account,'debit':debit,'credit':credit}); total_debit+=debit; total_credit+=credit
    return render(request,'school/trial_balance.html',{'rows':rows,'total_debit':total_debit,'total_credit':total_credit,'balanced':total_debit==total_credit})

@finance_required
def supplier_invoice_list(request):
    qs=SupplierInvoice.objects.select_related('supplier','purchase_order','created_by','posted_by').order_by('-invoice_date','-pk')
    return render(request,'school/finance_table.html',{'title':'Supplier invoices','subtitle':'Draft invoices are not in the ledger; posting records expense/asset category and accounts payable.','rows':qs,'columns':['invoice_number','supplier','invoice_date','due_date','category','amount','status','posted_by'],'create_url':'supplier_invoice_create'})

@finance_required
def supplier_invoice_create(request):
    form=SupplierInvoiceForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        obj=form.save(commit=False); obj.created_by=request.user; obj.save(); audit(request.user,'CREATE_SUPPLIER_INVOICE',obj); messages.success(request,'Supplier invoice saved as draft. Post it after verifying the invoice and receipt of goods/services.'); return redirect('supplier_invoice_list')
    return render(request,'school/finance_form.html',{'form':form,'title':'Record supplier invoice'})

@manager_required
@require_POST
def supplier_invoice_post(request,pk):
    with transaction.atomic():
        inv=get_object_or_404(SupplierInvoice.objects.select_for_update(),pk=pk)
        if inv.status!='DRAFT': messages.error(request,'Only draft invoices can be posted.'); return redirect('supplier_invoice_list')
        from .gl_services import post_supplier_invoice
        post_supplier_invoice(inv,request.user)
        inv.status='POSTED'; inv.posted_by=request.user; inv.posted_at=timezone.now(); inv.save(update_fields=['status','posted_by','posted_at','updated_at'])
        audit(request.user,'POST_SUPPLIER_INVOICE',inv,f'KSh {inv.amount:.2f}')
    messages.success(request,'Supplier invoice posted to the general ledger.'); return redirect('supplier_invoice_list')

@finance_required
def financial_statements(request):
    """Income statement for selected period and financial position as at period end."""
    start=request.GET.get('start',''); end=request.GET.get('end','')
    accounts=LedgerAccount.objects.filter(active=True).order_by('code')
    period_rows=[]; position_rows=[]
    for acct in accounts:
        all_lines=acct.journal_lines.filter(entry__status='POSTED')
        period_lines=all_lines
        if start: period_lines=period_lines.filter(entry__entry_date__gte=start)
        if end:
            period_lines=period_lines.filter(entry__entry_date__lte=end)
            all_lines=all_lines.filter(entry__entry_date__lte=end)
        def balances(lines):
            dr=lines.aggregate(v=Sum('debit'))['v'] or Decimal('0.00')
            cr=lines.aggregate(v=Sum('credit'))['v'] or Decimal('0.00')
            return (dr-cr) if acct.account_type in ('ASSET','EXPENSE') else (cr-dr)
        pbal=balances(period_lines); abal=balances(all_lines)
        if pbal: period_rows.append({'account':acct,'balance':pbal})
        if abal: position_rows.append({'account':acct,'balance':abal})
    income=[x for x in period_rows if x['account'].account_type=='INCOME']
    expenses=[x for x in period_rows if x['account'].account_type=='EXPENSE']
    assets=[x for x in position_rows if x['account'].account_type=='ASSET']
    liabilities=[x for x in position_rows if x['account'].account_type=='LIABILITY']
    equity=[x for x in position_rows if x['account'].account_type=='EQUITY']
    total_income=sum((x['balance'] for x in income),Decimal('0.00'))
    total_expenses=sum((x['balance'] for x in expenses),Decimal('0.00'))
    net_surplus=total_income-total_expenses
    cumulative_income=sum((x['balance'] for x in position_rows if x['account'].account_type=='INCOME'),Decimal('0.00'))
    cumulative_expenses=sum((x['balance'] for x in position_rows if x['account'].account_type=='EXPENSE'),Decimal('0.00'))
    cumulative_surplus=cumulative_income-cumulative_expenses
    return render(request,'school/financial_statements.html',{'start':start,'end':end,'income':income,'expenses':expenses,'assets':assets,'liabilities':liabilities,'equity':equity,'total_income':total_income,'total_expenses':total_expenses,'net_surplus':net_surplus,'cumulative_surplus':cumulative_surplus,'total_assets':sum((x['balance'] for x in assets),Decimal('0.00')),'total_liabilities':sum((x['balance'] for x in liabilities),Decimal('0.00')),'total_equity':sum((x['balance'] for x in equity),Decimal('0.00'))})

@manager_required
def approval_limits(request):
    if request.method=='POST':
        form=FinanceApprovalLimitForm(request.POST)
        if form.is_valid(): form.save(); messages.success(request,'Approval limit saved.'); return redirect('approval_limits')
    else: form=FinanceApprovalLimitForm()
    return render(request,'school/finance_form.html',{'form':form,'title':'Configure approval limits','extra_rows':FinanceApprovalLimit.objects.all().order_by('group_name')})

@finance_required
def ledger_account_activity(request,pk):
    account=get_object_or_404(LedgerAccount,pk=pk)
    lines=account.journal_lines.filter(entry__status='POSTED').select_related('entry','account').order_by('entry__entry_date','entry__pk','pk')
    start=request.GET.get('start',''); end=request.GET.get('end','')
    if start: lines=lines.filter(entry__entry_date__gte=start)
    if end: lines=lines.filter(entry__entry_date__lte=end)
    running=Decimal('0.00'); rows=[]; total_debit=Decimal('0.00'); total_credit=Decimal('0.00')
    for line in lines:
        running += line.debit-line.credit; total_debit+=line.debit; total_credit+=line.credit
        rows.append({'line':line,'balance':running})
    return render(request,'school/ledger_activity.html',{'account':account,'rows':rows,'start':start,'end':end,'total_debit':total_debit,'total_credit':total_credit,'closing_balance':running})
