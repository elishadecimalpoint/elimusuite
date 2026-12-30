"""Payroll: pay profiles, monthly runs, approval, payment (posted to the ledger), payslips and exports."""
import calendar
from decimal import Decimal, InvalidOperation
from io import BytesIO

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Sum, Count
from django.http import HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from school.access_control import permission_required, request_has_permission
from school.models import StaffMember, AuditEvent
from .calc import compute
from .models import PayrollSettings, PayProfile, PayComponent, PayrollRun, Payslip
from . import pdf

Z = Decimal('0')


def _dec(v):
    try:
        d = Decimal(str(v).replace(',', '').strip())
        return d if d >= 0 else None
    except (InvalidOperation, ValueError):
        return None


class ProfileForm(forms.ModelForm):
    class Meta:
        model = PayProfile
        fields = ['staff', 'category', 'designation', 'basic_salary', 'kra_pin', 'id_number', 'nssf_number', 'shif_number', 'payment_method', 'bank_name',
                  'bank_branch', 'bank_code', 'branch_code', 'account_number', 'mpesa_phone', 'paye_amount', 'shif_amount', 'nhif_amount', 'nssf_amount',
                  'apply_paye', 'apply_nssf', 'apply_shif', 'apply_housing_levy', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        taken = PayProfile.objects.exclude(pk=self.instance.pk or 0).values_list('staff_id', flat=True)
        self.fields['staff'].queryset = StaffMember.objects.filter(active=True).exclude(pk__in=taken).order_by('full_name')
        self.fields['staff'].label = 'Staff member'
        for f in self.fields.values():
            if isinstance(f.widget, forms.CheckboxInput):
                f.widget.attrs['class'] = 'form-check-input'
            elif isinstance(f.widget, forms.Select):
                f.widget.attrs['class'] = 'form-select'
            else:
                f.widget.attrs['class'] = 'form-control'


class SettingsForm(forms.ModelForm):
    bands_text = forms.CharField(label='PAYE bands (monthly)', widget=forms.Textarea(attrs={'rows': 5, 'class': 'form-control font-monospace'}),
                                 help_text='One band per line: width, rate%. Leave the width of the last band empty, e.g. ", 35".')

    class Meta:
        model = PayrollSettings
        fields = ['personal_relief', 'nssf_rate', 'nssf_lower_limit', 'nssf_upper_limit', 'shif_rate', 'shif_minimum', 'housing_levy_rate',
                  'deduct_before_paye', 'payslip_note']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['bands_text'].initial = '\n'.join(f"{'' if w is None else w}, {r}" for w, r in (self.instance.paye_bands or []))
        for n, f in self.fields.items():
            if n != 'bands_text':
                f.widget.attrs['class'] = 'form-check-input' if isinstance(f.widget, forms.CheckboxInput) else 'form-control'

    def clean_bands_text(self):
        bands = []
        for line in self.cleaned_data['bands_text'].splitlines():
            if not line.strip():
                continue
            w, _, r = line.partition(',')
            try:
                bands.append([float(w) if w.strip() else None, float(r)])
            except ValueError:
                raise forms.ValidationError(f'Cannot read "{line}".')
        if not bands or bands[-1][0] is not None:
            raise forms.ValidationError('The last band must have an empty width.')
        return bands

    def save(self, commit=True):
        self.instance.paye_bands = self.cleaned_data['bands_text']
        return super().save(commit)


def _snapshot(slip, when):
    p = slip.profile
    comps = [c for c in p.components.all() if not c.ends_after or c.ends_after >= when]
    slip.basic = p.basic_salary
    slip.allowances = [{'name': c.name, 'amount': str(c.amount), 'taxable': c.taxable} for c in comps if c.kind == 'ALLOWANCE']
    slip.other_deductions = [{'name': c.name, 'amount': str(c.amount)} for c in comps if c.kind == 'DEDUCTION']
    if p.pk:
        for loan in p.loans.filter(status='ACTIVE').prefetch_related('repayments'):
            due = loan.due_for(when)
            if due > 0:
                slip.other_deductions.append({'name': f'{loan} (bal. {loan.balance - due:,.0f})'[:60], 'amount': str(due), 'loan': loan.pk})


@permission_required('payroll.view')
def home(request):
    can_manage = request_has_permission(request, 'payroll.manage')
    today = timezone.localdate()
    if request.method == 'POST' and can_manage:
        try:
            y, mth = int(request.POST.get('year')), int(request.POST.get('month'))
            assert 2000 < y < 2100 and 1 <= mth <= 12
        except (TypeError, ValueError, AssertionError):
            messages.error(request, 'Choose a valid month.')
            return redirect('payroll_home')
        if PayrollRun.objects.filter(year=y, month=mth).exists():
            messages.error(request, 'A payroll for that month already exists.')
            return redirect('payroll_home')
        s = PayrollSettings.load()
        when = timezone.datetime(y, mth, calendar.monthrange(y, mth)[1]).date()
        with transaction.atomic():
            run = PayrollRun.objects.create(year=y, month=mth, created_by=request.user)
            n = 0
            for p in PayProfile.objects.filter(active=True, staff__active=True).prefetch_related('components'):
                slip = Payslip(run=run, profile=p)
                _snapshot(slip, when)
                compute(slip, s)
                slip.save()
                n += 1
        messages.success(request, f'Payroll for {run.label} prepared for {n} staff. Check it, add any one-off items, then approve.')
        return redirect('payroll_run', pk=run.pk)
    runs = PayrollRun.objects.annotate(n=Count('payslips'), gross=Sum('payslips__gross'), net=Sum('payslips__net'))
    profiles = PayProfile.objects.select_related('staff')
    counts = {k: profiles.filter(category=k, active=True).count() for k, _ in PayProfile.CATEGORY}
    monthly = profiles.filter(active=True).aggregate(t=Sum('basic_salary'))['t'] or Z
    return render(request, 'payroll/home.html', {'runs': runs, 'can_manage': can_manage, 'counts': counts, 'monthly_basic': monthly,
                                                 'profile_count': profiles.filter(active=True).count(), 'today': today,
                                                 'months': list(enumerate(calendar.month_name))[1:], 'years': range(today.year - 1, today.year + 2)})


@permission_required('payroll.view')
def staff_list(request):
    profiles = PayProfile.objects.select_related('staff').prefetch_related('components')
    cat = request.GET.get('category', '')
    if cat in dict(PayProfile.CATEGORY):
        profiles = profiles.filter(category=cat)
    missing = StaffMember.objects.filter(active=True, pay_profile__isnull=True).exclude(role__icontains='TSC').order_by('full_name')
    return render(request, 'payroll/staff.html', {'profiles': profiles, 'category': cat, 'categories': PayProfile.CATEGORY, 'missing': missing,
                                                  'can_manage': request_has_permission(request, 'payroll.manage')})


@permission_required('payroll.manage')
def profile_edit(request, pk=None):
    profile = get_object_or_404(PayProfile, pk=pk) if pk else None
    initial = {}
    if not profile and request.GET.get('staff'):
        initial['staff'] = request.GET['staff']
    form = ProfileForm(request.POST or None, instance=profile, initial=initial)
    if request.method == 'POST' and request.POST.get('action') == 'component' and profile:
        amt = _dec(request.POST.get('amount'))
        name = (request.POST.get('name') or '').strip()[:60]
        if amt and name and request.POST.get('kind') in ('ALLOWANCE', 'DEDUCTION'):
            PayComponent.objects.create(profile=profile, kind=request.POST['kind'], name=name, amount=amt,
                                        taxable=bool(request.POST.get('taxable')), ends_after=request.POST.get('ends_after') or None)
            messages.success(request, f'{name} added.')
        else:
            messages.error(request, 'Enter a name and an amount.')
        return redirect('payroll_profile_edit', pk=profile.pk)
    if request.method == 'POST' and request.POST.get('action') == 'remove_component' and profile:
        PayComponent.objects.filter(pk=request.POST.get('component'), profile=profile).delete()
        return redirect('payroll_profile_edit', pk=profile.pk)
    if request.method == 'POST' and form.is_valid():
        p = form.save()
        messages.success(request, f'Pay details saved for {p.staff.full_name}.')
        return redirect('payroll_profile_edit', pk=p.pk)
    preview = None
    if profile:
        slip = Payslip(profile=profile)
        _snapshot(slip, timezone.localdate())
        preview = compute(slip, PayrollSettings.load())
    return render(request, 'payroll/profile.html', {'form': form, 'profile': profile, 'preview': preview})


@permission_required('payroll.view')
def run_detail(request, pk):
    run = get_object_or_404(PayrollRun, pk=pk)
    can_manage = request_has_permission(request, 'payroll.manage')
    can_approve = request_has_permission(request, 'payroll.approve')
    s = PayrollSettings.load()
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'extra' and can_manage and run.status == 'DRAFT':
            slip = get_object_or_404(Payslip, pk=request.POST.get('slip'), run=run)
            amt, name = _dec(request.POST.get('amount')), (request.POST.get('name') or '').strip()[:60]
            if amt and name:
                if request.POST.get('kind') == 'DEDUCTION':
                    slip.extra_deductions = list(slip.extra_deductions) + [{'name': name, 'amount': str(amt)}]
                else:
                    slip.extra_allowances = list(slip.extra_allowances) + [{'name': name, 'amount': str(amt), 'taxable': bool(request.POST.get('taxable'))}]
                compute(slip, s)
                slip.save()
                messages.success(request, f'{name} added to {slip.profile.staff.full_name}.')
        elif action == 'clear_extra' and can_manage and run.status == 'DRAFT':
            slip = get_object_or_404(Payslip, pk=request.POST.get('slip'), run=run)
            slip.extra_allowances, slip.extra_deductions = [], []
            compute(slip, s)
            slip.save()
        elif action == 'statutory' and can_manage and run.status == 'DRAFT':
            n = 0
            for slip in run.payslips.select_related('profile'):
                ov = {}
                for key in ('paye', 'shif', 'nhif', 'nssf'):
                    raw = (request.POST.get(f'{key}_{slip.pk}') or '').replace(',', '').strip()
                    if raw != '':
                        d = _dec(raw)
                        if d is None:
                            messages.error(request, f'{slip.profile.staff.full_name}: {key.upper()} must be 0 or more.')
                            return redirect('payroll_run', pk=run.pk)
                        ov[key] = str(d)
                if ov != (slip.overrides or {}):
                    slip.overrides = ov
                    compute(slip, s)
                    slip.save()
                    n += 1
            messages.success(request, f'Statutory amounts saved for {n} payslip(s). Blank boxes are calculated automatically.')
        elif action == 'remove' and can_manage and run.status == 'DRAFT':
            Payslip.objects.filter(pk=request.POST.get('slip'), run=run).delete()
        elif action == 'refresh' and can_manage and run.status == 'DRAFT':
            when = timezone.datetime(run.year, run.month, calendar.monthrange(run.year, run.month)[1]).date()
            existing = {sl.profile_id: sl for sl in run.payslips.all()}
            for p in PayProfile.objects.filter(active=True, staff__active=True).prefetch_related('components'):
                slip = existing.get(p.pk) or Payslip(run=run, profile=p)
                _snapshot(slip, when)
                compute(slip, s)
                slip.save()
            messages.success(request, 'Payroll recalculated from current pay details and statutory rates.')
        elif action == 'approve' and can_approve and run.status == 'DRAFT':
            run.status, run.approved_by, run.approved_at = 'APPROVED', request.user, timezone.now()
            run.save()
            AuditEvent.objects.create(user=request.user, action='APPROVE', model_name='PayrollRun', object_reference=run.label, details='Payroll approved')
            messages.success(request, f'{run.label} payroll approved.')
        elif action == 'reopen' and can_approve and run.status == 'APPROVED':
            run.status = 'DRAFT'
            run.save()
        elif action == 'paid' and can_manage and run.status == 'APPROVED':
            run.status, run.paid_on = 'PAID', timezone.localdate()
            run.paid_from = request.POST.get('paid_from') if request.POST.get('paid_from') in ('BANK', 'MPESA', 'CASH') else 'BANK'
            run.save()
            from .extras import record_loan_deductions
            record_loan_deductions(run)
            try:
                _post_to_ledger(run, request.user)
                messages.success(request, f'{run.label} marked as paid and posted to the general ledger.')
            except Exception as exc:  # ledger issues should not lose the payment status
                messages.warning(request, f'Marked as paid, but the ledger posting failed: {exc}')
        return redirect('payroll_run', pk=run.pk)
    slips = list(run.payslips.select_related('profile__staff'))
    for x in slips:
        x.allow = x.gross - x.basic
        x.other = x.total_deductions - x.nssf - x.shif - x.nhif - x.housing_levy - x.paye
    totals = {k: sum((getattr(x, k) for x in slips), Z) for k in ('basic', 'gross', 'nssf', 'shif', 'nhif', 'housing_levy', 'paye', 'total_deductions', 'net', 'employer_nssf', 'employer_housing_levy')}
    totals['other'] = totals['total_deductions'] - totals['nssf'] - totals['shif'] - totals['nhif'] - totals['housing_levy'] - totals['paye']
    by_cat = {}
    for x in slips:
        c = by_cat.setdefault(x.profile.get_category_display(), {'n': 0, 'net': Z})
        c['n'] += 1
        c['net'] += x.net
    return render(request, 'payroll/run.html', {'run': run, 'slips': slips, 'totals': totals, 'by_cat': by_cat, 'can_manage': can_manage,
                                                'can_approve': can_approve, 'edit_statutory': request.GET.get('statutory') == '1' and can_manage and run.status == 'DRAFT'})


def _post_to_ledger(run, user):
    from school.gl_services import _post, account, account_for_cash
    slips = list(run.payslips.all())
    gross = sum((x.gross for x in slips), Z)
    er_nssf = sum((x.employer_nssf for x in slips), Z)
    er_ahl = sum((x.employer_housing_levy for x in slips), Z)
    nssf = sum((x.nssf for x in slips), Z)
    shif = sum((x.shif for x in slips), Z)
    nhif = sum((x.nhif for x in slips), Z)
    ahl = sum((x.housing_levy for x in slips), Z)
    paye = sum((x.paye for x in slips), Z)
    net = sum((x.net for x in slips), Z)
    other = sum((x.total_deductions for x in slips), Z) - nssf - shif - nhif - ahl - paye
    lines = [(account('5000', 'Staff costs and salaries', 'EXPENSE'), gross + er_nssf + er_ahl, 0, 'Gross pay and employer contributions')]
    for code, name, amt in (('2110', 'PAYE payable', paye), ('2120', 'NSSF payable', nssf + er_nssf), ('2130', 'SHIF payable', shif), ('2135', 'NHIF payable', nhif),
                            ('2140', 'Housing levy payable', ahl + er_ahl), ('2150', 'Other salary deductions payable', other)):
        if amt > 0:
            lines.append((account(code, name, 'LIABILITY'), 0, amt, name))
    lines.append((account_for_cash(run.paid_from), 0, net, 'Net salaries paid'))
    _post('PAYROLL', f'{run.year}-{run.month:02d}', run.paid_on, f'Payroll {run.label}', lines, user=user)


@permission_required('payroll.view')
def run_export(request, pk, kind):
    run = get_object_or_404(PayrollRun, pk=pk)
    slips = list(run.payslips.select_related('profile__staff'))
    school = request.current_school
    from . import returns
    if kind in returns.KINDS:
        return returns.csv_response(kind, run, slips)
    if kind == 'payslips':
        one = request.GET.get('slip')
        if one:
            slips = [s for s in slips if str(s.pk) == one]
        resp = HttpResponse(pdf.payslips_pdf(slips, school, PayrollSettings.load()), content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="payslips-{run.year}-{run.month:02d}.pdf"'
        return resp
    if kind == 'register':
        resp = HttpResponse(pdf.register_pdf(run, slips, school), content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="payroll-register-{run.year}-{run.month:02d}.pdf"'
        return resp
    if kind == 'excel':
        return _excel(run, slips, school)
    if kind in ('eft', 'mpesa'):
        from .extras import bank_file
        return bank_file(run, slips, school, kind)
    raise Http404


def _excel(run, slips, school):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    bold, fill = Font(bold=True), PatternFill('solid', fgColor='E8EEF7')

    def sheet(ws, title, head, rows):
        ws.title = title
        ws.append([f'{school.name} — {title} — {run.label}'])
        ws['A1'].font = Font(bold=True, size=12)
        ws.append(head)
        for c in ws[2]:
            c.font, c.fill = bold, fill
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ws.column_dimensions[col[1].column_letter].width = max(12, min(40, max(len(str(c.value or '')) for c in col[1:]) + 2))

    reg = []
    for s in slips:
        other = float(s.total_deductions - s.nssf - s.shif - s.nhif - s.housing_levy - s.paye)
        reg.append([s.profile.staff.staff_number, s.profile.staff.full_name, s.profile.get_category_display(), s.profile.kra_pin, float(s.basic),
                    float(s.gross - s.basic), float(s.gross), float(s.nssf), float(s.shif), float(s.nhif), float(s.housing_levy), float(s.taxable_pay), float(s.paye),
                    other, float(s.net)])
    sheet(wb.active, 'Payroll register', ['Staff no.', 'Name', 'Category', 'KRA PIN', 'Basic', 'Allowances', 'Gross', 'NSSF', 'SHA/SHIF', 'NHIF', 'Housing levy',
                                          'Taxable pay', 'PAYE', 'Other deductions', 'Net pay'], reg)
    sheet(wb.create_sheet(), 'Bank & M-Pesa', ['Name', 'Method', 'Bank', 'Branch', 'Account / phone', 'Net pay'],
          [[s.profile.staff.full_name, s.profile.get_payment_method_display(), s.profile.bank_name, s.profile.bank_branch,
            s.profile.account_number if s.profile.payment_method == 'BANK' else s.profile.mpesa_phone, float(s.net)] for s in slips])
    sheet(wb.create_sheet(), 'Statutory returns', ['Name', 'KRA PIN', 'NSSF no.', 'SHA no.', 'Gross', 'PAYE', 'NSSF employee', 'NSSF employer', 'SHA/SHIF', 'NHIF',
                                                   'Housing levy employee', 'Housing levy employer'],
          [[s.profile.staff.full_name, s.profile.kra_pin, s.profile.nssf_number, s.profile.shif_number, float(s.gross), float(s.paye), float(s.nssf),
            float(s.employer_nssf), float(s.shif), float(s.nhif), float(s.housing_levy), float(s.employer_housing_levy)] for s in slips])
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="payroll-{run.year}-{run.month:02d}.xlsx"'
    return resp


@permission_required('payroll.manage')
def settings_view(request):
    s = PayrollSettings.load()
    form = SettingsForm(request.POST or None, instance=s)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Statutory rates saved. They apply to payrolls you prepare or recalculate from now on.')
        return redirect('payroll_settings')
    return render(request, 'payroll/settings.html', {'form': form})


def my_payslips(request):
    if not request.user.is_authenticated:
        return redirect('login')
    staff = StaffMember.objects.filter(user=request.user).first()
    slips = Payslip.objects.filter(profile__staff=staff, run__status__in=['APPROVED', 'PAID']).select_related('run') if staff else Payslip.objects.none()
    if request.GET.get('pdf'):
        slip = get_object_or_404(slips, pk=request.GET['pdf'])
        resp = HttpResponse(pdf.payslips_pdf([slip], request.current_school, PayrollSettings.load()), content_type='application/pdf')
        resp['Content-Disposition'] = f'inline; filename="payslip-{slip.run.year}-{slip.run.month:02d}.pdf"'
        return resp
    return render(request, 'payroll/mine.html', {'slips': slips, 'staff': staff})
