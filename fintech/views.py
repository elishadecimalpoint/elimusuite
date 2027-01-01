import csv
import io
import json
import os
from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse, HttpResponseForbidden, Http404
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from academics.forms import StyledModelForm
from school import funds
from school.access_control import permission_required, request_has_permission
from school.models import (
    LedgerAccount, Student, Guardian, FeeCharge, Payment, PaymentAllocation, BankAccount, BankStatementLine,
    PaymentVoucher, AuditEvent, TransportRoute, TransportStop, Loan, FeeItem, SchoolProfile,
)
from school.tenant import set_current_school_id, reset_current_school_id
from . import ipsas, mpesa
from .models import FinancialPeriod, Budget, BudgetLine, MpesaConfig, MpesaTransaction, StkPushRequest, BankStatementImport


def _audit(request, action, model, ref, details=''):
    AuditEvent.objects.create(user=request.user if request.user.is_authenticated else None, action=action, model_name=model,
                              object_reference=str(ref), details=details[:2000], ip_address=request.META.get('REMOTE_ADDR'))


def _period(request):
    """Resolve the reporting period from ?period= or ?start=&end= (defaults: current financial year from reporting settings)."""
    today = timezone.localdate()
    period = FinancialPeriod.objects.filter(pk=request.GET.get('period') or 0).first()
    if period:
        return period.start_date, period.end_date, period
    from .assets import settings_for
    fy_start, fy_end = settings_for(request.current_school).fiscal_year(today) if getattr(request, 'current_school', None) else (date(today.year, 1, 1), date(today.year, 12, 31))
    start = parse_date(request.GET.get('start') or '') or fy_start
    end = parse_date(request.GET.get('end') or '') or fy_end
    if end < start:
        start, end = end, start
    return start, end, None


# ================================================================== IPSAS statements
@permission_required('finance.view')
def ipsas_statements(request):
    start, end, period = _period(request)
    budgets = Budget.objects.order_by('-start_date')
    budget = budgets.filter(pk=request.GET.get('budget') or 0).first() or budgets.filter(start_date__lte=end, end_date__gte=start).first()
    ctx = {
        'start': start, 'end': end, 'period': period, 'periods': FinancialPeriod.objects.all(), 'budgets': budgets, 'budget': budget,
        'perf': ipsas.financial_performance(start, end), 'pos': ipsas.financial_position(end),
        'changes': ipsas.changes_in_net_assets(start, end), 'cash': ipsas.cash_flow(start, end),
        'bva': ipsas.budget_vs_actual(budget) if budget else None, 'tab': request.GET.get('tab', 'performance'),
    }
    if request.GET.get('export') == 'xlsx':
        return _export_xlsx(request, ctx)
    return render(request, 'fintech/ipsas.html', ctx)


def _export_xlsx(request, ctx):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    school = request.current_school.name if request.current_school else 'School'
    bold = Font(bold=True)

    def sheet(title, header):
        ws = wb.create_sheet(title[:31])
        ws.append([school]); ws['A1'].font = Font(bold=True, size=13)
        ws.append([header]); ws.append([])
        ws.column_dimensions['A'].width = 58
        ws.column_dimensions['B'].width = 18
        return ws

    p = ctx['perf']
    ws = sheet('Financial performance', f'Statement of Financial Performance for the period {ctx["start"]:%d %b %Y} to {ctx["end"]:%d %b %Y}')
    ws.append(['Revenue', 'KES']); ws.cell(ws.max_row, 1).font = bold
    for g in p['revenue']:
        ws.append([g['label'], float(g['total'])])
    ws.append(['Total revenue', float(p['total_revenue'])]); ws.cell(ws.max_row, 1).font = bold
    ws.append([]); ws.append(['Expenses']); ws.cell(ws.max_row, 1).font = bold
    for g in p['expenses']:
        ws.append([g['label'], float(g['total'])])
    ws.append(['Total expenses', float(p['total_expenses'])]); ws.cell(ws.max_row, 1).font = bold
    ws.append(['Surplus / (deficit) for the period', float(p['surplus'])]); ws.cell(ws.max_row, 1).font = bold

    pos = ctx['pos']
    ws = sheet('Financial position', f'Statement of Financial Position as at {ctx["end"]:%d %b %Y}')
    for title, groups, total in [('Current assets', pos['current_assets'], pos['total_current_assets']),
                                 ('Non-current assets', pos['noncurrent_assets'], pos['total_noncurrent_assets']),
                                 ('Current liabilities', pos['current_liabilities'], pos['total_current_liabilities']),
                                 ('Non-current liabilities', pos['noncurrent_liabilities'], pos['total_noncurrent_liabilities'])]:
        ws.append([title]); ws.cell(ws.max_row, 1).font = bold
        for g in groups:
            ws.append([g['label'], float(g['total'])])
        ws.append([f'Total {title.lower()}', float(total)]); ws.append([])
    ws.append(['Total assets', float(pos['total_assets'])])
    ws.append(['Total liabilities', float(pos['total_liabilities'])])
    ws.append(['Net assets', float(pos['total_assets'] - pos['total_liabilities'])]); ws.cell(ws.max_row, 1).font = bold
    ws.append([]); ws.append(['Represented by']); ws.cell(ws.max_row, 1).font = bold
    for g in pos['equity']:
        ws.append([g['label'], float(g['total'])])
    ws.append(['Accumulated surplus (income less expenses to date)', float(pos['surplus_to_date'])])
    ws.append(['Total net assets', float(pos['net_assets'])]); ws.cell(ws.max_row, 1).font = bold

    c = ctx['changes']
    ws = sheet('Changes in net assets', f'Statement of Changes in Net Assets for the period ended {ctx["end"]:%d %b %Y}')
    for label, v in [('Balance at start of period', c['opening']), ('Surplus / (deficit) for the period', c['surplus']),
                     ('Capital contributions and other movements', c['other_movements']), ('Balance at end of period', c['closing'])]:
        ws.append([label, float(v)])

    cf = ctx['cash']
    ws = sheet('Cash flow', f'Cash Flow Statement (direct method) for the period ended {ctx["end"]:%d %b %Y}')
    for section, label in [('operating', 'Cash flows from operating activities'), ('investing', 'Cash flows from investing activities'), ('financing', 'Cash flows from financing activities')]:
        ws.append([label]); ws.cell(ws.max_row, 1).font = bold
        for r in cf['rows']:
            if r['section'] == section:
                ws.append([r['label'], float(r['amount'])])
        ws.append([f'Net cash from {section} activities', float(cf[section])]); ws.append([])
    ws.append(['Net increase / (decrease) in cash', float(cf['net'])])
    ws.append(['Cash and cash equivalents at start', float(cf['opening'])])
    ws.append(['Cash and cash equivalents at end', float(cf['closing'])]); ws.cell(ws.max_row, 1).font = bold

    if ctx['bva']:
        b = ctx['bva']
        ws = sheet('Budget vs actual', f'Statement of Comparison of Budget and Actual Amounts — {ctx["budget"].name}')
        ws.append(['Account', 'Original budget', 'Final budget', 'Actual', 'Variance', '% used'])
        for key, title in [('income', 'Revenue'), ('expense', 'Expenditure')]:
            ws.append([title]); ws.cell(ws.max_row, 1).font = bold
            for r in b[key]['rows']:
                ws.append([f'{r["account"].code} {r["account"].name}', float(r['original']), float(r['final']), float(r['actual']), float(r['variance']), float(r['pct']) if r['pct'] is not None else None])
            ws.append([f'Total {title.lower()}', float(b[key]['original']), float(b[key]['final']), float(b[key]['actual']), float(b[key]['variance'])])
        for col in 'CDEF':
            ws.column_dimensions[col].width = 16
    del wb['Sheet']
    resp = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="IPSAS-statements-{ctx["end"]:%Y-%m-%d}.xlsx"'
    wb.save(resp)
    return resp


# ================================================================== Chart of accounts, budgets, periods
IPSAS_STARTER_CHART = [
    ('1150', 'Capitation and grants receivable', 'ASSET'), ('1300', 'Inventories (stores, food, stationery)', 'ASSET'),
    ('1500', 'Property, plant and equipment', 'ASSET'), ('1590', 'Accumulated depreciation', 'ASSET'),
    ('2200', 'Provisions', 'LIABILITY'), ('3100', 'Reserves', 'EQUITY'),
    ('4050', 'Boarding and other exchange fees', 'INCOME'), ('4200', 'Government capitation grants', 'INCOME'),
    ('4300', 'Donations and bursaries received', 'INCOME'), ('5050', 'Board of Management staff wages', 'EXPENSE'),
    ('5700', 'Depreciation', 'EXPENSE'), ('5800', 'Bank charges', 'EXPENSE'), ('5900', 'Boarding, food and catering', 'EXPENSE'),
]


class LedgerCategoryForm(StyledModelForm):
    class Meta:
        model = LedgerAccount
        fields = ['ipsas_category']


class BudgetForm(StyledModelForm):
    class Meta:
        model = Budget
        fields = ['name', 'start_date', 'end_date', 'notes']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'}),
                   'notes': forms.Textarea(attrs={'rows': 2})}


class PeriodForm(StyledModelForm):
    class Meta:
        model = FinancialPeriod
        fields = ['name', 'start_date', 'end_date']
        widgets = {'start_date': forms.DateInput(attrs={'type': 'date'}), 'end_date': forms.DateInput(attrs={'type': 'date'})}


@permission_required('finance.view')
def budget_list(request):
    can_manage = request_has_permission(request, 'budgets.manage')
    form = BudgetForm(request.POST or None)
    if request.method == 'POST' and can_manage:
        action = request.POST.get('action')
        if action == 'seed_chart':
            made = 0
            from school.management.commands.seed_finance_accounts import ACCOUNTS
            for code, name, kind in list(ACCOUNTS) + IPSAS_STARTER_CHART:
                _a, created = LedgerAccount.objects.get_or_create(code=code, defaults={'name': name, 'account_type': kind, 'system_account': True})
                made += int(created)
            messages.success(request, f'Added {made} account(s) to the chart. Review the IPSAS lines below with your accountant.')
            return redirect('budget_list')
        if action == 'category':
            acct = get_object_or_404(LedgerAccount, pk=request.POST.get('account'))
            cat = request.POST.get('ipsas_category', '')
            if cat in dict(LedgerAccount.IPSAS_CATEGORY):
                acct.ipsas_category = cat
                acct.save(update_fields=['ipsas_category', 'updated_at'])
                messages.success(request, f'{acct.code} now reports as "{ipsas.LABELS.get(ipsas.category_for(acct))}".')
            return redirect('budget_list')
        if action == 'budget' and form.is_valid():
            b = form.save()
            messages.success(request, 'Budget created. Enter the amounts for each account.')
            return redirect('budget_detail', pk=b.pk)
    accounts = [{'a': a, 'category': ipsas.category_for(a), 'label': ipsas.LABELS.get(ipsas.category_for(a))} for a in LedgerAccount.objects.order_by('code')]
    return render(request, 'fintech/budgets.html', {'accounts': accounts, 'budgets': Budget.objects.all(), 'form': form, 'can_manage': can_manage,
                                                     'categories': LedgerAccount.IPSAS_CATEGORY})


@permission_required('finance.view')
def budget_detail(request, pk):
    budget = get_object_or_404(Budget, pk=pk)
    can_manage = request_has_permission(request, 'budgets.manage')
    accounts = LedgerAccount.objects.filter(account_type__in=['INCOME', 'EXPENSE'], active=True).order_by('account_type', 'code')
    lines = {l.account_id: l for l in budget.lines.all()}
    if request.method == 'POST' and can_manage:
        action = request.POST.get('action', 'save')
        if action == 'approve':
            if not budget.lines.exists():
                messages.error(request, 'Add budget amounts before approving.')
            else:
                budget.status, budget.approved_by, budget.approved_at = 'APPROVED', request.user, timezone.now()
                budget.save()
                _audit(request, 'Approved budget', 'Budget', budget.pk)
                messages.success(request, 'Budget approved. Later changes are recorded as the final (revised) budget.')
            return redirect('budget_detail', pk=pk)
        errors = 0
        with transaction.atomic():
            for acct in accounts:
                raw = (request.POST.get(f'amt_{acct.pk}') or '').replace(',', '').strip()
                if raw == '':
                    continue
                try:
                    val = Decimal(raw)
                    if val < 0:
                        raise InvalidOperation
                except InvalidOperation:
                    errors += 1
                    continue
                line = lines.get(acct.pk) or BudgetLine(budget=budget, account=acct)
                if budget.status == 'DRAFT':
                    line.original_amount = val
                elif val != line.original_amount or line.final_amount is not None:
                    line.final_amount = val
                    budget.status = 'REVISED'
                line.save()
            budget.save()
        messages.success(request, 'Budget saved.' + (f' {errors} value(s) ignored: use positive numbers.' if errors else ''))
        return redirect('budget_detail', pk=pk)
    rows = [{'a': a, 'line': lines.get(a.pk)} for a in accounts]
    return render(request, 'fintech/budget_detail.html', {'budget': budget, 'rows': rows, 'can_manage': can_manage,
                                                           'bva': ipsas.budget_vs_actual(budget)})


@permission_required('finance.view')
def period_list(request):
    can_manage = request_has_permission(request, 'finance.manage')
    form = PeriodForm(request.POST or None)
    if request.method == 'POST' and can_manage:
        action = request.POST.get('action')
        if action == 'create' and form.is_valid():
            form.save()
            messages.success(request, 'Financial period added.')
            return redirect('period_list')
        if action in ('close', 'reopen'):
            p = get_object_or_404(FinancialPeriod, pk=request.POST.get('period'))
            p.is_closed = action == 'close'
            p.closed_by, p.closed_at = (request.user, timezone.now()) if p.is_closed else (None, None)
            p.save()
            _audit(request, f'Financial period {action}d', 'FinancialPeriod', p.name)
            messages.success(request, f'{p.name} {"closed: no postings can be dated inside it" if p.is_closed else "reopened"}.')
            return redirect('period_list')
    return render(request, 'fintech/periods.html', {'periods': FinancialPeriod.objects.all(), 'form': form, 'can_manage': can_manage})


# ================================================================== M-Pesa
class MpesaConfigForm(StyledModelForm):
    consumer_key = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text='Leave blank to keep the saved value.')
    consumer_secret = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False), help_text='Leave blank to keep the saved value.')
    passkey = forms.CharField(label='Lipa na M-Pesa passkey', required=False, widget=forms.PasswordInput(render_value=False), help_text='Leave blank to keep the saved value.')

    class Meta:
        model = MpesaConfig
        fields = ['environment', 'shortcode', 'shortcode_type', 'transport_shortcode', 'others_shortcode', 'store_number', 'stk_enabled', 'auto_receipt', 'active']


def _config(request):
    return MpesaConfig.objects.first()


def _callback_base(request, config):
    from django.conf import settings as _dj
    base = getattr(_dj, 'PUBLIC_BASE_URL', '') or request.build_absolute_uri('/').rstrip('/')
    return f'{base}/payments/callback/{config.callback_token}'


@permission_required('finance.view')
def mpesa_home(request):
    config = _config(request)
    can_config = request_has_permission(request, 'mpesa.manage')
    can_receipt = request_has_permission(request, 'finance.manage')
    form = MpesaConfigForm(request.POST or None, instance=config) if can_config else None
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'config' and can_config and form.is_valid():
            cfg = form.save(commit=False)
            for f in ('consumer_key', 'consumer_secret', 'passkey'):
                cfg.set_secret(f, form.cleaned_data.get(f, '').strip())
            cfg.save()
            _audit(request, 'Updated M-Pesa settings', 'MpesaConfig', cfg.shortcode, cfg.environment)
            messages.success(request, 'M-Pesa settings saved.')
            return redirect('mpesa_home')
        if action == 'register' and can_config and config:
            base = _callback_base(request, config)
            try:
                mpesa.register_c2b_urls(config, f'{base}/c2b/confirm/', f'{base}/c2b/validate/')
                messages.success(request, 'Paybill/till confirmation URL registered with Safaricom.')
            except mpesa.MpesaError as exc:
                messages.error(request, f'Registration failed: {exc}')
            return redirect('mpesa_home')
        if action == 'stk' and can_receipt and config:
            student = get_object_or_404(Student, pk=request.POST.get('student'))
            try:
                req = mpesa.stk_push(config, student=student, phone=request.POST.get('phone', ''), amount=request.POST.get('amount', ''),
                                     callback_url=f'{_callback_base(request, config)}/stk/', user=request.user)
                messages.success(request, f'Prompt sent to {req.phone}. The receipt appears here once the parent enters their PIN.')
            except mpesa.MpesaError as exc:
                messages.error(request, str(exc))
            return redirect('mpesa_home')
        if action == 'match' and can_receipt:
            txn = get_object_or_404(MpesaTransaction, pk=request.POST.get('txn'), status='UNMATCHED')
            student = Student.objects.filter(Q(pk=request.POST.get('student') or 0) | Q(admission_number__iexact=request.POST.get('admission', '').strip())).first()
            if not student:
                messages.error(request, 'Choose a learner (or type an exact admission number).')
            else:
                payment = mpesa.receipt_transaction(txn, student, request.user)
                messages.success(request, f'Receipted {txn.trans_id} to {student.full_name} as {payment.receipt_number}.' if payment else 'Not receipted: see the note on the transaction.')
            return redirect('mpesa_home')
        if action == 'ignore' and can_receipt:
            txn = get_object_or_404(MpesaTransaction, pk=request.POST.get('txn'), status='UNMATCHED')
            txn.status, txn.note, txn.matched_by = 'IGNORED', request.POST.get('note', '')[:255] or 'Not school fees', request.user
            txn.save()
            _audit(request, 'Ignored M-Pesa transaction', 'MpesaTransaction', txn.trans_id, txn.note)
            return redirect('mpesa_home')
        if action == 'manual' and can_receipt:
            try:
                txn, created = mpesa.record_transaction(trans_id=request.POST.get('trans_id', '').strip().upper(), amount=request.POST.get('amount'),
                                                        source='MANUAL', msisdn=request.POST.get('phone', ''), bill_ref=request.POST.get('admission', ''))
                messages.success(request, f'{txn.trans_id}: {txn.get_status_display()}.' if created else f'{txn.trans_id} was already recorded.')
            except mpesa.MpesaError as exc:
                messages.error(request, str(exc))
            return redirect('mpesa_home')
        if action == 'statement' and can_receipt:
            upload = request.FILES.get('file')
            if not upload or not upload.name.lower().endswith('.csv') or upload.size > 5 * 1024 * 1024:
                messages.error(request, 'Upload the M-Pesa statement as CSV (max 5 MB).')
            else:
                text = upload.read().decode('utf-8-sig', errors='replace')
                lines = text.splitlines()
                start = next((i for i, l in enumerate(lines) if 'receipt' in l.lower()), 0)  # skip portal header block
                created, matched, skipped = mpesa.import_mpesa_statement(csv.DictReader(io.StringIO('\n'.join(lines[start:]))), request.user)
                messages.success(request, f'Statement imported: {created} new, {matched} receipted automatically, {skipped} skipped (duplicates or withdrawals).')
            return redirect('mpesa_home')
    status = request.GET.get('status', '')
    txns = MpesaTransaction.objects.select_related('student', 'payment')
    if status:
        txns = txns.filter(status=status)
    today = timezone.localdate()
    stats = {
        'today': MpesaTransaction.objects.filter(trans_time__date=today).exclude(status__in=['IGNORED', 'DUPLICATE']).aggregate(t=Sum('amount'))['t'] or 0,
        'unmatched': MpesaTransaction.objects.filter(status='UNMATCHED').count(),
        'month': MpesaTransaction.objects.filter(trans_time__year=today.year, trans_time__month=today.month, status='RECEIPTED').aggregate(t=Sum('amount'))['t'] or 0,
    }
    return render(request, 'fintech/mpesa.html', {
        'config': config, 'form': form, 'can_config': can_config, 'can_receipt': can_receipt, 'txns': txns[:200], 'status': status,
        'stats': stats, 'stk_requests': StkPushRequest.objects.select_related('student')[:15],
        'students': Student.objects.filter(status='ACTIVE').order_by('last_name', 'first_name').only('pk', 'first_name', 'last_name', 'admission_number'),
        'callback_base': _callback_base(request, config) if config else '',
    })


def _callback_school(token):
    config = MpesaConfig.all_objects.select_related('school').filter(callback_token=token, active=True, school__status='ACTIVE').first()
    if not config:
        raise Http404
    return config


def _ip_allowed(request):
    allowed = [x.strip() for x in os.environ.get('MPESA_ALLOWED_IPS', '').split(',') if x.strip()]
    if not allowed:
        return True
    from safeguard.throttle import client_ip
    return client_ip(request) in allowed  # address added by our own proxy, not the spoofable first entry


@csrf_exempt
@require_POST
def mpesa_callback(request, token, kind):
    """Endpoints Safaricom calls. Authenticated by the secret token in the URL (+ optional IP allow-list)."""
    if not _ip_allowed(request):
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Rejected'}, status=403)
    config = _callback_school(token)
    try:
        payload = json.loads(request.body.decode() or '{}')
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({'ResultCode': 1, 'ResultDesc': 'Bad JSON'}, status=400)
    tok = set_current_school_id(config.school_id)
    try:
        if kind == 'c2b/validate':
            return JsonResponse({'ResultCode': 0, 'ResultDesc': 'Accepted'})
        if kind == 'c2b/confirm':
            mpesa.handle_c2b_confirmation(config, payload)
        elif kind == 'stk':
            mpesa.handle_stk_callback(config, payload)
        else:
            raise Http404
    except mpesa.MpesaError as exc:
        AuditEvent.objects.create(school_id=config.school_id, action='MPESA_CALLBACK_ERROR', model_name='MpesaTransaction', details=str(exc)[:2000])
    finally:
        reset_current_school_id(tok)
    return JsonResponse({'ResultCode': 0, 'ResultDesc': 'Accepted'})


# ================================================================== Family portal: fees & STK push
def _family_students(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        return list(guardian.students.filter(status='ACTIVE'))
    return list(Student.objects.filter(user=request.user))


@permission_required('portal.view')
def portal_fees(request):
    students = _family_students(request)
    config = _config(request)
    from .models import BankChannel
    if request.method == 'POST':
        student = next((s for s in students if str(s.pk) == request.POST.get('student')), None)
        provider = (request.POST.get('provider') or 'MPESA').upper()
        phone, amount = request.POST.get('phone', ''), request.POST.get('amount', '')
        fund = (request.POST.get('fund') or 'FEES').upper()
        if not student:
            messages.error(request, 'Select a learner linked to your family account.')
        elif provider == 'KCB':
            channel = BankChannel.objects.filter(pk=request.POST.get('bank_channel'), bank='KCB',
                                                 active=True, api_enabled=True, show_to_parents=True).first()
            if not channel:
                messages.error(request, 'The selected KCB payment channel is not available.')
            else:
                try:
                    from . import kcb
                    callback = request.build_absolute_uri(reverse('kcb_stk_callback', args=[channel.ipn_token]))
                    req, result = kcb.stk_push(channel, student=student, phone=phone, amount=amount,
                                               callback_url=callback, fund=fund, user=request.user)
                    messages.success(request, f'KCB payment request {req.checkout_request_id} submitted. Check your phone and follow the bank prompt. Your receipt will appear after KCB confirms payment.')
                except kcb.KCBError as exc:
                    messages.error(request, str(exc))
        elif provider == 'MPESA':
            if not config or not config.active or not config.stk_enabled:
                messages.error(request, 'M-Pesa online payment is not available.')
            else:
                try:
                    mpesa.stk_push(config, student=student, phone=phone, amount=amount,
                                   callback_url=f'{_callback_base(request, config)}/stk/', user=request.user)
                    messages.success(request, 'Check your phone and enter your M-Pesa PIN. Your receipt appears below once payment completes.')
                except mpesa.MpesaError as exc:
                    messages.error(request, str(exc))
        else:
            messages.error(request, 'Unsupported payment provider.')
        return redirect('portal_fees')
    rows = []
    for s in students:
        acc = funds.account(s)
        rows.append({'student': s, **acc['fees'], 'transport': acc['transport'], 'others': acc['others'],
                     'payments': Payment.objects.filter(student=s, status='ACTIVE').order_by('-payment_date')[:10],
                     'pending': StkPushRequest.objects.filter(student=s, status='PENDING', created_at__gte=timezone.now() - timezone.timedelta(minutes=5)).exists()})
    guardian = Guardian.objects.filter(user=request.user).first()
    bank_channels = BankChannel.objects.filter(active=True, show_to_parents=True)
    kcb_channels = bank_channels.filter(bank='KCB', api_enabled=True, purpose__in=['FEES', 'TRANSPORT', 'OTHERS'])
    return render(request, 'fintech/portal_fees.html', {'rows': rows, 'config': config, 'default_phone': guardian.phone if guardian else '',
                                                        'bank_channels': bank_channels, 'kcb_channels': kcb_channels})


# ================================================================== Bank statement import
def _parse_amount(text):
    text = (text or '').replace(',', '').replace('KES', '').replace('KSh', '').strip()
    if not text:
        return None
    neg = text.startswith('(') and text.endswith(')')
    try:
        val = Decimal(text.strip('()'))
    except InvalidOperation:
        return None
    return -val if neg else val


def _parse_date(text):
    from datetime import datetime
    text = (text or '').strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d %b %Y', '%d-%b-%Y', '%d/%m/%y', '%m/%d/%Y'):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


@permission_required('finance.manage')
def bank_import(request):
    accounts = BankAccount.objects.filter(active=True)
    if request.method == 'POST':
        account = get_object_or_404(BankAccount, pk=request.POST.get('account'))
        upload = request.FILES.get('file')
        if not upload or not upload.name.lower().endswith('.csv') or upload.size > 5 * 1024 * 1024:
            messages.error(request, 'Upload the bank statement as a CSV file (max 5 MB).')
            return redirect('bank_import')
        text = upload.read().decode('utf-8-sig', errors='replace')
        reader = csv.DictReader(io.StringIO(text))
        fields = {f.strip().lower(): f for f in (reader.fieldnames or [])}
        pick = lambda *names: next((fields[n] for n in names if n in fields), None)
        c_date, c_desc, c_ref = pick('date', 'transaction date', 'value date', 'posting date'), pick('description', 'narration', 'details', 'particulars'), pick('reference', 'ref', 'cheque no', 'cheque number', 'transaction reference')
        c_amt, c_in, c_out = pick('amount'), pick('credit', 'money in', 'deposits', 'paid in'), pick('debit', 'money out', 'withdrawals', 'paid out')
        if not c_date or not (c_amt or c_in or c_out):
            messages.error(request, 'The CSV needs a Date column and either Amount, or Credit/Debit columns.')
            return redirect('bank_import')
        created = skipped = matched = 0
        dates = []
        with transaction.atomic():
            batch = BankStatementImport.objects.create(account=account, file_name=upload.name[:200], imported_by=request.user)
            for row in reader:
                d = _parse_date(row.get(c_date))
                amt = _parse_amount(row.get(c_amt)) if c_amt else ((_parse_amount(row.get(c_in)) or Decimal('0')) - (_parse_amount(row.get(c_out)) or Decimal('0')))
                if not d or not amt:
                    skipped += 1
                    continue
                desc = (row.get(c_desc) or '').strip()[:240] if c_desc else ''
                ref = (row.get(c_ref) or '').strip()[:100] if c_ref else ''
                if BankStatementLine.objects.filter(account=account, transaction_date=d, amount_signed=amt, reference=ref, description=desc).exists():
                    skipped += 1
                    continue
                line = BankStatementLine(account=account, transaction_date=d, description=desc or '(no description)', reference=ref, amount_signed=amt)
                if amt > 0:
                    cand = Payment.objects.filter(status='ACTIVE', amount=amt, method__in=['BANK', 'CHEQUE'], bank_statement_matches__isnull=True)
                    strong = cand.filter(reference__iexact=ref).first() if ref else None
                    if strong:
                        line.matched_payment, line.reconciled, line.reconciled_by, line.reconciled_at = strong, True, request.user, timezone.now()
                        matched += 1
                else:
                    cand = PaymentVoucher.objects.filter(status='PAID', amount=-amt, bank_statement_matches__isnull=True)
                    strong = cand.filter(reference__iexact=ref).first() if ref else None
                    if strong:
                        line.matched_voucher, line.reconciled, line.reconciled_by, line.reconciled_at = strong, True, request.user, timezone.now()
                        matched += 1
                line.save()
                created += 1
                dates.append(d)
            batch.lines_created, batch.lines_skipped, batch.auto_matched = created, skipped, matched
            batch.period_from, batch.period_to = (min(dates), max(dates)) if dates else (None, None)
            batch.save()
        _audit(request, 'Imported bank statement', 'BankStatementImport', batch.pk, f'{created} lines, {matched} matched')
        messages.success(request, f'Imported {created} line(s); {matched} matched by reference and reconciled; {skipped} skipped. Reconcile the rest on the bank reconciliation page.')
        return redirect('statement_line_list')
    return render(request, 'fintech/bank_import.html', {'accounts': accounts, 'imports': BankStatementImport.objects.select_related('account', 'imported_by')[:20]})


# ================================================================== Transport stops & library fines
class StopForm(StyledModelForm):
    class Meta:
        model = TransportStop
        fields = ['route', 'name', 'order', 'term_amount', 'active']


@permission_required('transport.view')
def transport_stops(request):
    can_manage = request_has_permission(request, 'transport.manage')
    form = StopForm(request.POST or None)
    form.fields['route'].queryset = TransportRoute.objects.filter(active=True)
    if request.method == 'POST' and can_manage:
        if request.POST.get('action') == 'delete':
            stop = get_object_or_404(TransportStop, pk=request.POST.get('stop'))
            if stop.assignments.exists():
                stop.active = False
                stop.save()
                messages.info(request, 'Stop has learners assigned, so it was deactivated instead of deleted.')
            else:
                stop.delete()
                messages.success(request, 'Stop deleted.')
            return redirect('transport_stops')
        if form.is_valid():
            form.save()
            messages.success(request, 'Pickup point saved.')
            return redirect('transport_stops')
    stops = TransportStop.objects.select_related('route')
    return render(request, 'fintech/transport_stops.html', {'stops': stops, 'form': form, 'can_manage': can_manage})


@permission_required('library.manage')
def library_fines(request):
    school = request.current_school
    today = timezone.localdate()
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'rate':
            try:
                rate = Decimal(request.POST.get('rate') or '0')
                if rate < 0:
                    raise InvalidOperation
                SchoolProfile.objects.filter(pk=school.pk).update(library_fine_per_day=rate)
                messages.success(request, f'Fine rate set to KSh {rate} per overdue day.')
            except InvalidOperation:
                messages.error(request, 'Enter a valid amount.')
        elif action == 'bill':
            if not request_has_permission(request, 'finance.manage'):
                return HttpResponseForbidden('Billing a fine to fees needs finance permission (ask the bursar).')
            loan = get_object_or_404(Loan, pk=request.POST.get('loan'))
            term = mpesa.current_term(today)
            if not loan.fine_amount or loan.fine_amount <= 0:
                messages.error(request, 'This loan has no fine to bill.')
            elif not term:
                messages.error(request, 'Set up academic terms first.')
            elif 'Billed to fees' in (loan.notes or ''):
                messages.info(request, 'Already billed.')
            else:
                item, _ = FeeItem.objects.get_or_create(name='Library fine', defaults={'description': 'Overdue, lost or damaged library books'})
                charge = FeeCharge.objects.create(student=loan.student, academic_year=term.academic_year, term=term, fee_item=item,
                                                  amount=loan.fine_amount, notes=f'Library: {loan.copy.accession_number}')
                from school.gl_services import post_fee_charge
                post_fee_charge(charge, request.user)
                loan.notes = (loan.notes + f'\nBilled to fees {today:%d %b %Y}').strip()
                loan.save(update_fields=['notes', 'updated_at'])
                messages.success(request, f'KSh {loan.fine_amount} added to {loan.student.full_name}\'s fee statement.')
        return redirect('library_fines')
    school.refresh_from_db()
    rate = school.library_fine_per_day or Decimal('0')
    overdue = [{'loan': l, 'days': (today - l.due_date).days, 'suggested': rate * (today - l.due_date).days}
               for l in Loan.objects.filter(returned_at__isnull=True, due_date__lt=today, student__isnull=False).select_related('student', 'copy__book')]
    fined = Loan.objects.filter(fine_amount__gt=0, student__isnull=False).select_related('student', 'copy__book').order_by('-returned_at')[:50]
    return render(request, 'fintech/library_fines.html', {'rate': rate, 'overdue': overdue, 'fined': fined,
                                                           'can_bill': request_has_permission(request, 'finance.manage')})
