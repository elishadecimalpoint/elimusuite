"""IPSAS annual reporting: settings, fixed assets, depreciation, grants, impairment and the annual report pack."""
from datetime import date
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from academics.forms import StyledModelForm
from school.access_control import permission_required, request_has_permission
from school.gl_services import LedgerPostingError
from . import assets as svc
from .annual import annual_pack, readiness, fy_label
from .models import ReportingSettings, FixedAsset, DepreciationRun, GrantReceipt


class ReportingSettingsForm(StyledModelForm):
    class Meta:
        model = ReportingSettings
        fields = ['financial_year_start_month', 'entity_type', 'principal_name', 'board_chair_name', 'bursar_name', 'bankers', 'auditors',
                  'impairment_0_30', 'impairment_31_90', 'impairment_91_180', 'impairment_over_180', 'accounting_policies', 'management_responsibility']
        widgets = {'bankers': forms.Textarea(attrs={'rows': 2}), 'accounting_policies': forms.Textarea(attrs={'rows': 14}),
                   'management_responsibility': forms.Textarea(attrs={'rows': 8})}


class FixedAssetForm(StyledModelForm):
    class Meta:
        model = FixedAsset
        fields = ['tag', 'description', 'category', 'location', 'acquisition_date', 'cost', 'residual_value', 'useful_life_years', 'funding', 'supplier', 'reference']
        widgets = {'acquisition_date': forms.DateInput(attrs={'type': 'date'})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['useful_life_years'].required = False
        self.fields['useful_life_years'].help_text = 'Leave blank for the default for the category.'

    def clean(self):
        data = super().clean()
        if data.get('useful_life_years') in (None, '') and data.get('category'):
            data['useful_life_years'] = FixedAsset.DEFAULT_LIFE[data['category']]
        tag = data.get('tag')
        if tag and FixedAsset.objects.filter(tag__iexact=tag).exclude(pk=self.instance.pk).exists():
            self.add_error('tag', 'Another asset already has this tag.')
        return data


class GrantForm(StyledModelForm):
    class Meta:
        model = GrantReceipt
        fields = ['date', 'grantor_type', 'grantor', 'amount', 'received_into', 'reference', 'conditional', 'conditions']
        widgets = {'date': forms.DateInput(attrs={'type': 'date'}), 'conditions': forms.Textarea(attrs={'rows': 2})}


def _can_manage(request):
    return request_has_permission(request, 'finance.manage')


# ------------------------------------------------------------------ settings
@permission_required('finance.view')
def reporting_settings(request):
    obj = svc.settings_for(request.current_school)
    form = ReportingSettingsForm(request.POST or None, instance=obj)
    if request.method == 'POST':
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to change reporting settings.')
        elif form.is_valid():
            form.save()
            messages.success(request, 'Reporting settings saved.')
            return redirect('reporting_settings')
    start, end = obj.fiscal_year(timezone.localdate())
    return render(request, 'fintech/reporting_settings.html', {'form': form, 'fy_start': start, 'fy_end': end, 'can_manage': _can_manage(request)})


# ------------------------------------------------------------------ fixed assets
@permission_required('finance.view')
def asset_register(request):
    form = FixedAssetForm(request.POST or None, initial={'acquisition_date': timezone.localdate()})
    if request.method == 'POST' and request.POST.get('action') == 'add':
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to add assets.')
        elif form.is_valid():
            asset = form.save(commit=False)
            asset.useful_life_years = form.cleaned_data['useful_life_years']
            asset.save()
            svc.post_acquisition(asset, request.user)  # a ledger refusal rolls the whole request back (ATOMIC_REQUESTS)
            messages.success(request, f'{asset.tag} added to the register{"" if asset.funding == "POSTED" else " and posted to the ledger"}.')
            return redirect('asset_register')
    if request.method == 'POST' and request.POST.get('action') == 'depreciate':
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to run depreciation.')
        else:
            run_date = parse_date(request.POST.get('run_date') or '') or timezone.localdate()
            try:
                run = svc.run_depreciation(run_date, request.user)
                messages.success(request, f'Depreciation of {run.total:,.2f} charged to {run_date:%d %b %Y}.' if run.total else 'Depreciation run recorded; no charge was due.')
            except LedgerPostingError as exc:
                messages.error(request, str(exc))
            return redirect('asset_register')
    qs = FixedAsset.objects.all().order_by('status', 'category', 'tag')
    cat = request.GET.get('category')
    if cat:
        qs = qs.filter(category=cat)
    status = request.GET.get('status', 'IN_USE')
    if status:
        qs = qs.filter(status=status)
    active = FixedAsset.objects.filter(status='IN_USE')
    totals = active.aggregate(cost=Sum('cost'), dep=Sum('accumulated_depreciation'))
    by_cat = []
    for code, label in FixedAsset.CATEGORY:
        agg = active.filter(category=code).aggregate(cost=Sum('cost'), dep=Sum('accumulated_depreciation'))
        if agg['cost']:
            by_cat.append({'label': label, 'cost': agg['cost'], 'nbv': agg['cost'] - (agg['dep'] or 0)})
    return render(request, 'fintech/assets.html', {
        'assets': qs, 'form': form, 'categories': FixedAsset.CATEGORY, 'cat': cat, 'status': status, 'by_cat': by_cat,
        'total_cost': totals['cost'] or 0, 'total_nbv': (totals['cost'] or 0) - (totals['dep'] or 0), 'runs': DepreciationRun.objects.all()[:8],
        'can_manage': _can_manage(request), 'today': timezone.localdate(), 'default_life': FixedAsset.DEFAULT_LIFE})


@permission_required('finance.view')
def asset_detail(request, pk):
    asset = get_object_or_404(FixedAsset, pk=pk)
    if request.method == 'POST' and request.POST.get('action') in ('dispose', 'write_off'):
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to dispose of assets.')
            return redirect('asset_detail', pk=pk)
        when = parse_date(request.POST.get('disposal_date') or '') or timezone.localdate()
        try:
            proceeds = Decimal(request.POST.get('proceeds') or '0')
        except Exception:
            proceeds = Decimal('0')
        write_off = request.POST.get('action') == 'write_off'
        try:
            _, gain = svc.dispose_asset(asset, when, Decimal('0') if write_off else proceeds, request.POST.get('received_into', 'BANK'), request.user, write_off)
            messages.success(request, f'{asset.tag} {"written off" if write_off else "disposed"}. ' +
                             (f'Gain of {gain:,.2f}.' if gain > 0 else f'Loss of {-gain:,.2f}.' if gain < 0 else 'No gain or loss.'))
        except LedgerPostingError as exc:
            messages.error(request, str(exc))
        return redirect('asset_detail', pk=pk)
    return render(request, 'fintech/asset_detail.html', {'asset': asset, 'lines': asset.depreciation_lines.select_related('run').order_by('-period_to'),
                                                         'can_manage': _can_manage(request), 'today': timezone.localdate()})


# ------------------------------------------------------------------ grants
@permission_required('finance.view')
def grants(request):
    form = GrantForm(request.POST or None)
    if request.method == 'POST':
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to record grants.')
            return redirect('grant_list')
        if request.POST.get('action') == 'recognise':
            g = get_object_or_404(GrantReceipt, pk=request.POST.get('grant'))
            try:
                svc.recognise_grant(g, parse_date(request.POST.get('on_date') or '') or timezone.localdate(), request.user)
                messages.success(request, f'{g.grantor} grant recognised as revenue.')
            except LedgerPostingError as exc:
                messages.error(request, str(exc))
            return redirect('grant_list')
        if form.is_valid():
            g = form.save(commit=False)
            g.recorded_by = request.user
            g.save()
            svc.post_grant(g, request.user)
            messages.success(request, f'Grant of {g.amount:,.2f} recorded' + (' as a liability until its conditions are met.' if g.conditional else ' as revenue.'))
            return redirect('grant_list')
    s = svc.settings_for(request.current_school)
    start, end = s.fiscal_year(timezone.localdate())
    qs = GrantReceipt.objects.order_by('-date')
    year = qs.filter(date__gte=start, date__lte=end)
    return render(request, 'fintech/grants.html', {
        'grants': qs[:200], 'form': form, 'can_manage': _can_manage(request), 'fy_start': start, 'fy_end': end,
        'year_total': year.aggregate(t=Sum('amount'))['t'] or 0,
        'unspent': qs.filter(conditional=True, recognised_on__isnull=True).aggregate(t=Sum('amount'))['t'] or 0, 'today': timezone.localdate()})


# ------------------------------------------------------------------ impairment
@permission_required('finance.view')
def impairment(request):
    s = svc.settings_for(request.current_school)
    as_at = parse_date(request.POST.get('as_at') or request.GET.get('as_at') or '') or timezone.localdate()
    if request.method == 'POST':
        if not _can_manage(request):
            messages.error(request, 'You do not have permission to post impairment.')
        else:
            try:
                entry, target, change = svc.post_impairment(s, as_at, request.user)
                messages.success(request, 'Allowance already matches the ageing; nothing posted.' if entry is None else
                                 f'Allowance adjusted by {change:,.2f} to {target:,.2f} ({entry.entry_number}).')
            except LedgerPostingError as exc:
                messages.error(request, str(exc))
        return redirect(f"{request.path}?as_at={as_at:%Y-%m-%d}")
    lines, target = svc.impairment_target(s, as_at)
    booked = svc.current_allowance(as_at)
    return render(request, 'fintech/impairment.html', {'lines': lines, 'target': target, 'booked': booked, 'change': target - booked,
                                                       'gross': sum((l[1] for l in lines), Decimal('0')), 'as_at': as_at, 'can_manage': _can_manage(request)})


# ------------------------------------------------------------------ annual report pack
def _year_options(s, today):
    start, end = s.fiscal_year(today)
    out = []
    for i in range(6):
        st = start.replace(year=start.year - i)
        en = end.replace(year=end.year - i)
        out.append({'value': st.isoformat(), 'label': f'FY {fy_label(st, en)} ({st:%d %b %Y} – {en:%d %b %Y})', 'start': st, 'end': en})
    return out


@permission_required('finance.view')
def annual_report(request):
    s = svc.settings_for(request.current_school)
    years = _year_options(s, timezone.localdate())
    chosen = next((y for y in years if y['value'] == request.GET.get('year')), None)
    picked = parse_date(request.GET.get('year') or '')
    if chosen is None and picked:
        st, en = s.fiscal_year(picked)
        chosen = {'value': st.isoformat(), 'label': f'FY {fy_label(st, en)} ({st:%d %b %Y} – {en:%d %b %Y})', 'start': st, 'end': en}
        years.insert(0, chosen)
    chosen = chosen or years[0]
    pack = annual_pack(request.current_school, chosen['start'], chosen['end'])
    fmt = request.GET.get('export')
    if fmt in ('pdf', 'xlsx'):
        from .annual_export import build_pdf, build_xlsx
        data = build_pdf(pack) if fmt == 'pdf' else build_xlsx(pack)
        ctype = 'application/pdf' if fmt == 'pdf' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        resp = HttpResponse(data, content_type=ctype)
        resp['Content-Disposition'] = f'attachment; filename="annual-report-FY{pack["label"].replace("/", "-")}.{fmt}"'
        return resp
    return render(request, 'fintech/annual_report.html', {'pack': pack, 'years': years, 'chosen': chosen, 'checks': readiness(pack)})
