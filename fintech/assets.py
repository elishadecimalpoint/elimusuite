"""IPSAS 17 fixed assets, IPSAS 23 grants and receivables impairment — all posted through the general ledger."""
import calendar
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum

from school.gl_services import _post, account, account_for_cash, LedgerPostingError
from school.models import LedgerAccount, JournalLine, FeeCharge, PaymentAllocation
from .models import FixedAsset, DepreciationRun, DepreciationLine, GrantReceipt, ReportingSettings

D0 = Decimal('0.00')
CENT = Decimal('0.01')
ACCUM_DEP = ('1590', 'Accumulated depreciation', 'ASSET')
DEP_EXPENSE = ('5700', 'Depreciation', 'EXPENSE')


def settings_for(school):
    obj, _ = ReportingSettings.all_objects.get_or_create(school=school)
    return obj


def asset_account(category):
    code = FixedAsset.ACCOUNT[category]
    name = dict(FixedAsset.CATEGORY)[category]
    acct = account(code, f'PPE – {name}', 'ASSET')
    if not acct.ipsas_category:
        acct.ipsas_category = 'PPE'
        acct.save(update_fields=['ipsas_category', 'updated_at'])
    return acct


def _months_between(start, end):
    """Calendar months between two dates (start inclusive, end exclusive); part months pro-rata by days in that month."""
    total, cur = Decimal('0'), start
    while cur < end:
        days_in_month = calendar.monthrange(cur.year, cur.month)[1]
        next_month = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        seg_end = min(end, next_month)
        total += Decimal((seg_end - cur).days) / Decimal(days_in_month)
        cur = seg_end
    return total


def post_acquisition(asset, user=None):
    if asset.funding == 'POSTED':
        return None
    credit = {
        'BANK': lambda: account_for_cash('BANK'),
        'PAYABLE': lambda: account('2000', 'Suppliers payable', 'LIABILITY'),
        'DONATED': lambda: account('4300', 'Donations and bursaries received', 'INCOME'),
        'OPENING': lambda: account('3000', 'Accumulated school funds', 'EQUITY'),
    }[asset.funding]()
    return _post('ASSET_ACQ', f'FA-{asset.pk}', asset.acquisition_date, f'Asset acquired: {asset.tag} {asset.description}',
                 [(asset_account(asset.category), asset.cost, D0, asset.description), (credit, D0, asset.cost, asset.get_funding_display())], user)


def depreciation_for(asset, upto):
    """Straight-line depreciation from the later of acquisition / last run to `upto`, capped at cost − residual."""
    if asset.status != 'IN_USE' or not asset.useful_life_years or asset.category == 'LAND':
        return D0, None
    start = (asset.depreciated_to + timedelta(days=1)) if asset.depreciated_to else asset.acquisition_date
    if upto < start:
        return D0, None
    end_exclusive = upto + timedelta(days=1)
    annual = (asset.cost - asset.residual_value) / Decimal(asset.useful_life_years)
    amount = (annual * _months_between(start, end_exclusive) / 12).quantize(CENT, rounding=ROUND_HALF_UP)
    remaining = asset.cost - asset.residual_value - asset.accumulated_depreciation
    return max(D0, min(amount, remaining)), start


@transaction.atomic
def run_depreciation(run_date, user=None):
    if DepreciationRun.objects.filter(run_date__gte=run_date).exists():
        raise LedgerPostingError(f'Depreciation has already been run up to {DepreciationRun.objects.order_by("-run_date").first().run_date:%d %b %Y}.')
    run = DepreciationRun.objects.create(run_date=run_date, run_by=user)
    total = D0
    for asset in FixedAsset.objects.select_for_update().filter(status='IN_USE', acquisition_date__lte=run_date):
        amount, start = depreciation_for(asset, run_date)
        if amount > 0:
            DepreciationLine.objects.create(run=run, asset=asset, period_from=start, period_to=run_date, amount=amount)
            asset.accumulated_depreciation += amount
            total += amount
        asset.depreciated_to = run_date
        asset.save(update_fields=['accumulated_depreciation', 'depreciated_to', 'updated_at'])
    run.total = total
    if total > 0:
        entry = _post('DEPRECIATION', f'DEP-{run.pk}', run_date, f'Depreciation to {run_date:%d %b %Y}',
                      [(account(*DEP_EXPENSE), total, D0, 'Depreciation charge'), (account(*ACCUM_DEP), D0, total, 'Accumulated depreciation')], user)
        run.journal_reference = entry.entry_number
    run.save(update_fields=['total', 'journal_reference', 'updated_at'])
    return run


@transaction.atomic
def dispose_asset(asset, disposal_date, proceeds, received_into='BANK', user=None, write_off=False):
    asset = FixedAsset.objects.select_for_update().get(pk=asset.pk)
    if asset.status != 'IN_USE':
        raise LedgerPostingError('This asset has already been disposed of.')
    amount, start = depreciation_for(asset, disposal_date)  # catch-up depreciation to disposal date
    lines = []
    if amount > 0:
        _post('DEPRECIATION', f'DEP-DISP-{asset.pk}', disposal_date, f'Depreciation to disposal: {asset.tag}',
              [(account(*DEP_EXPENSE), amount, D0, asset.tag), (account(*ACCUM_DEP), D0, amount, asset.tag)], user)
        asset.accumulated_depreciation += amount
    proceeds = Decimal(proceeds or 0)
    nbv = asset.cost - asset.accumulated_depreciation
    gain = proceeds - nbv
    if proceeds > 0:
        lines.append((account_for_cash(received_into), proceeds, D0, 'Disposal proceeds'))
    if asset.accumulated_depreciation > 0:
        lines.append((account(*ACCUM_DEP), asset.accumulated_depreciation, D0, 'Remove accumulated depreciation'))
    lines.append((asset_account(asset.category), D0, asset.cost, 'Remove asset cost'))
    if gain > 0:
        lines.append((account('4410', 'Gain on disposal of assets', 'INCOME'), D0, gain, 'Gain on disposal'))
    elif gain < 0:
        lines.append((account('5910', 'Loss on disposal of assets', 'EXPENSE'), -gain, D0, 'Loss on disposal'))
    _post('ASSET_DISP', f'FA-DISP-{asset.pk}', disposal_date, f'Asset {"written off" if write_off else "disposed"}: {asset.tag}', lines, user)
    asset.status = 'WRITTEN_OFF' if write_off else 'DISPOSED'
    asset.disposal_date, asset.disposal_proceeds, asset.depreciated_to = disposal_date, proceeds, disposal_date
    asset.save()
    return asset, gain


def ppe_schedule(start, end):
    """IPSAS 17 reconciliation of carrying amounts per category for the period."""
    rows = OrderedDict((c, defaultdict(lambda: D0)) for c, _ in FixedAsset.CATEGORY)
    for a in FixedAsset.objects.all():
        r = rows[a.category]
        acquired_before = a.acquisition_date < start
        disposed_before = a.disposal_date and a.disposal_date < start
        if a.acquisition_date > end or disposed_before:
            continue
        dep_before = a.depreciation_lines.filter(period_to__lt=start).aggregate(t=Sum('amount'))['t'] or D0
        dep_in = a.depreciation_lines.filter(period_to__gte=start, period_to__lte=end).aggregate(t=Sum('amount'))['t'] or D0
        disposed_in = a.disposal_date and start <= a.disposal_date <= end
        if a.disposal_date and start <= a.disposal_date <= end:
            # catch-up depreciation at disposal is in the ledger, not lines; approximate from asset totals
            dep_in = a.accumulated_depreciation - dep_before
        if acquired_before:
            r['cost_bf'] += a.cost
            r['dep_bf'] += dep_before
        else:
            r['additions'] += a.cost
        r['charge'] += dep_in
        if disposed_in:
            r['disposals'] += a.cost
            r['dep_disposals'] += a.accumulated_depreciation
    out = []
    for cat, r in rows.items():
        cost_cf = r['cost_bf'] + r['additions'] - r['disposals']
        dep_cf = r['dep_bf'] + r['charge'] - r['dep_disposals']
        if any([r['cost_bf'], r['additions'], r['disposals']]):
            out.append({'category': dict(FixedAsset.CATEGORY)[cat], 'cost_bf': r['cost_bf'], 'additions': r['additions'], 'disposals': r['disposals'],
                        'cost_cf': cost_cf, 'dep_bf': r['dep_bf'], 'charge': r['charge'], 'dep_disposals': r['dep_disposals'], 'dep_cf': dep_cf,
                        'nbv': cost_cf - dep_cf})
    totals = {k: sum((x[k] for x in out), D0) for k in ('cost_bf', 'additions', 'disposals', 'cost_cf', 'dep_bf', 'charge', 'dep_disposals', 'dep_cf', 'nbv')}
    return out, totals


# ------------------------------------------------------------------ IPSAS 23 grants
GRANT_REVENUE = {'CAPITATION': ('4200', 'Government capitation grants'), 'INFRASTRUCTURE': ('4210', 'Government infrastructure grants'),
                 'BURSARY': ('4220', 'Bursaries received'), 'DONOR': ('4300', 'Donations and bursaries received'), 'OTHER': ('4290', 'Other grants')}
UNSPENT_GRANTS = ('2150', 'Unspent conditional grants', 'LIABILITY')


def _grant_revenue_account(grant):
    code, name = GRANT_REVENUE[grant.grantor_type]
    acct = account(code, name, 'INCOME')
    if not acct.ipsas_category:
        acct.ipsas_category = 'REV_NONEXCHANGE'
        acct.save(update_fields=['ipsas_category', 'updated_at'])
    return acct


def post_grant(grant, user=None):
    credit = account(*UNSPENT_GRANTS) if grant.conditional else _grant_revenue_account(grant)
    if grant.conditional and credit.ipsas_category in ('', 'DEFERRED_REVENUE'):
        credit.ipsas_category = 'UNSPENT_GRANTS'
        credit.save(update_fields=['ipsas_category', 'updated_at'])
    return _post('GRANT', f'GR-{grant.pk}', grant.date, f'{grant.get_grantor_type_display()}: {grant.grantor}',
                 [(account_for_cash(grant.received_into), grant.amount, D0, grant.reference or grant.grantor),
                  (credit, D0, grant.amount, 'Conditions not yet met' if grant.conditional else 'Non-exchange revenue')], user)


def recognise_grant(grant, on_date, user=None):
    if not grant.conditional or grant.recognised_on:
        raise LedgerPostingError('Only an unrecognised conditional grant can be recognised.')
    entry = _post('GRANT_RECOGNISE', f'GR-REC-{grant.pk}', on_date, f'Conditions met: {grant.grantor}',
                  [(account(*UNSPENT_GRANTS), grant.amount, D0, 'Release unspent grant'), (_grant_revenue_account(grant), D0, grant.amount, 'Recognise revenue')], user)
    grant.recognised_on = on_date
    grant.save(update_fields=['recognised_on', 'updated_at'])
    return entry


# ------------------------------------------------------------------ receivables impairment
ALLOWANCE = ('1190', 'Allowance for impairment of receivables', 'ASSET')
IMPAIRMENT_EXPENSE = ('5920', 'Impairment of receivables', 'EXPENSE')


def ageing(as_at):
    buckets = [D0, D0, D0, D0]
    for c in FeeCharge.objects.filter(created_at__date__lte=as_at):
        paid = PaymentAllocation.objects.filter(charge=c, payment__status='ACTIVE', payment__payment_date__lte=as_at).aggregate(t=Sum('amount'))['t'] or D0
        due = c.amount - paid
        if due <= 0:
            continue
        age = (as_at - (c.due_date or c.created_at.date())).days
        buckets[0 if age <= 30 else 1 if age <= 90 else 2 if age <= 180 else 3] += due
    return buckets


def impairment_target(settings_obj, as_at):
    b = ageing(as_at)
    rates = [settings_obj.impairment_0_30, settings_obj.impairment_31_90, settings_obj.impairment_91_180, settings_obj.impairment_over_180]
    lines = [(label, amt, rate, (amt * rate / 100).quantize(CENT)) for label, amt, rate in zip(['0–30 days', '31–90 days', '91–180 days', 'Over 180 days'], b, rates)]
    return lines, sum((l[3] for l in lines), D0)


def current_allowance(as_at=None):
    acct = LedgerAccount.objects.filter(code=ALLOWANCE[0]).first()
    if not acct:
        return D0
    qs = JournalLine.objects.filter(account=acct, entry__status__in=['POSTED', 'REVERSED'])
    if as_at:
        qs = qs.filter(entry__entry_date__lte=as_at)
    agg = qs.aggregate(dr=Sum('debit'), cr=Sum('credit'))
    return (agg['cr'] or D0) - (agg['dr'] or D0)


def post_impairment(settings_obj, as_at, user=None):
    lines, target = impairment_target(settings_obj, as_at)
    change = target - current_allowance(as_at)
    if change == 0:
        return None, target, change
    allowance = account(*ALLOWANCE)
    if allowance.ipsas_category != 'RECEIVABLE_EXCHANGE':
        allowance.ipsas_category = 'RECEIVABLE_EXCHANGE'
        allowance.save(update_fields=['ipsas_category', 'updated_at'])
    expense = account(*IMPAIRMENT_EXPENSE)
    if not expense.ipsas_category:
        expense.ipsas_category = 'EXP_OTHER'
        expense.save(update_fields=['ipsas_category', 'updated_at'])
    entry_lines = [(expense, change, D0, 'Increase in allowance'), (allowance, D0, change, 'Allowance for impairment')] if change > 0 else \
                  [(allowance, -change, D0, 'Decrease in allowance'), (expense, D0, -change, 'Reversal of impairment')]
    entry = _post('IMPAIRMENT', f'IMP-{as_at:%Y%m%d}', as_at, f'Receivables impairment as at {as_at:%d %b %Y}', entry_lines, user)
    return entry, target, change
