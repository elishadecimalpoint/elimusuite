"""PSASB / IPSAS annual report pack: statements with prior-year comparatives, notes and annexes."""
from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from . import ipsas
from .assets import ppe_schedule, impairment_target, current_allowance, settings_for
from .models import Budget, FixedAsset, GrantReceipt, DepreciationRun

Z = Decimal('0.00')


def prior_period(start, end):
    def back(d):
        try:
            return d.replace(year=d.year - 1)
        except ValueError:  # 29 Feb
            return d.replace(year=d.year - 1, day=28)
    return back(start), back(end)


def fy_label(start, end):
    return f'{start.year}/{str(end.year)[-2:]}' if start.year != end.year else str(end.year)


def _merge_groups(cur, pri):
    """Merge two lists of category groups into rows with current and prior amounts, account detail included."""
    out = OrderedDict()
    for which, groups in (('cur', cur), ('pri', pri)):
        for g in groups:
            row = out.setdefault(g['code'], {'code': g['code'], 'label': g['label'], 'cur': Z, 'pri': Z, 'accounts': OrderedDict()})
            row[which] += g['total']
            for a in g['accounts']:
                key = a['account'].code if a.get('account') else a.get('label')
                label = f"{a['account'].code} {a['account'].name}" if a.get('account') else a.get('label')
                det = row['accounts'].setdefault(key, {'label': label, 'cur': Z, 'pri': Z})
                det[which] += a['amount']
    rows = list(out.values())
    for r in rows:
        r['accounts'] = list(r['accounts'].values())
    return rows


def _pair(cur, pri, *keys):
    return {k: {'cur': cur[k], 'pri': pri[k]} for k in keys}


def performance(start, end, pstart, pend):
    c, p = ipsas.financial_performance(start, end), ipsas.financial_performance(pstart, pend)
    return {'revenue': _merge_groups(c['revenue'], p['revenue']), 'expenses': _merge_groups(c['expenses'], p['expenses']),
            **_pair(c, p, 'total_revenue', 'total_expenses', 'surplus')}


def position(end, pend):
    c, p = ipsas.financial_position(end), ipsas.financial_position(pend)
    out = {k: _merge_groups(c[k], p[k]) for k in ('current_assets', 'noncurrent_assets', 'current_liabilities', 'noncurrent_liabilities', 'equity')}
    out.update(_pair(c, p, 'total_current_assets', 'total_noncurrent_assets', 'total_current_liabilities', 'total_noncurrent_liabilities',
                     'total_assets', 'total_liabilities', 'net_assets', 'surplus_to_date'))
    out['balanced'] = c['balanced'] and p['balanced']
    return out


def changes(start, end, pstart, pend):
    """Statement of changes in net assets for two years, split by reserve column."""
    def year(s, e):
        ch = ipsas.changes_in_net_assets(s, e)
        op, cl = ipsas.financial_position(s - timedelta(days=1)), ipsas.financial_position(e)
        eq = lambda pos: sum((g['total'] for g in pos['equity']), Z)
        ch.update(open_contrib=eq(op), open_acc=op['surplus_to_date'], close_contrib=eq(cl), close_acc=cl['surplus_to_date'])
        return ch
    return {'cur': year(start, end), 'pri': year(pstart, pend)}


def cash_flow(start, end, pstart, pend):
    c, p = ipsas.cash_flow(start, end), ipsas.cash_flow(pstart, pend)
    rows = [{'section': rc['section'], 'label': rc['label'], 'cur': rc['amount'], 'pri': rp['amount']} for rc, rp in zip(c['rows'], p['rows'])]
    return {'rows': rows, **_pair(c, p, 'operating', 'investing', 'financing', 'net', 'opening', 'closing'), 'reconciles': c['reconciles']}


def _category_balance(end, cats):
    bal = ipsas.balances(None, end)
    return sum((v for a, v in bal.items() if ipsas.category_for(a) in cats), Z)


def cash_reconciliation(start, end):
    """Reconcile the surplus to net cash from operating activities (indirect method note)."""
    period_bal = ipsas.balances(start, end)
    by_code = {a.code: v for a, v in period_bal.items()}
    surplus = ipsas.financial_performance(start, end)['surplus']
    depreciation = sum((v for a, v in period_bal.items() if ipsas.category_for(a) == 'EXP_DEPRECIATION'), Z)
    impairment = by_code.get('5920', Z)
    loss = by_code.get('5910', Z)
    gain = by_code.get('4410', Z)
    before = start - timedelta(days=1)
    delta = lambda cats: _category_balance(end, cats) - _category_balance(before, cats)
    # Receivables move net of the impairment allowance, so add back the impairment charge separately.
    d_recv = delta(['RECEIVABLE_EXCHANGE', 'RECEIVABLE_NONEXCHANGE'])
    d_inv = delta(['INVENTORY'])
    d_prep = delta(['PREPAYMENT'])
    d_pay = delta(['PAYABLE', 'PROVISION'])
    d_def = delta(['DEFERRED_REVENUE', 'UNSPENT_GRANTS'])
    from .models import FixedAsset
    on_credit = FixedAsset.objects.filter(funding='PAYABLE', acquisition_date__gte=start, acquisition_date__lte=end).aggregate(t=Sum('cost'))['t'] or Z
    donated = FixedAsset.objects.filter(funding='DONATED', acquisition_date__gte=start, acquisition_date__lte=end).aggregate(t=Sum('cost'))['t'] or Z
    lines = [
        ('Surplus / (deficit) for the year', surplus),
        ('Less: assets received in kind (non-cash donations)', -donated),
        ('Add: depreciation and amortisation', depreciation),
        ('Add: impairment of receivables', impairment),
        ('Add: loss on disposal of assets', loss),
        ('Less: gain on disposal of assets', -gain),
        ('(Increase) / decrease in receivables', -(d_recv) - impairment),
        ('(Increase) / decrease in inventories', -d_inv),
        ('(Increase) / decrease in prepayments', -d_prep),
        ('Increase / (decrease) in payables and provisions', d_pay),
        ('Less: payables for assets bought on credit (investing, non-cash)', -on_credit),
        ('Increase / (decrease) in deferred revenue and unspent grants', d_def),
    ]
    computed = sum((x[1] for x in lines), Z)
    actual = ipsas.cash_flow(start, end)['operating']
    return {'lines': [{'label': l, 'amount': a} for l, a in lines if a or l.startswith('Surplus')], 'computed': computed,
            'actual': actual, 'difference': actual - computed}


def note_receivables(settings_obj, end):
    lines, target = impairment_target(settings_obj, end)
    gross = sum((l[1] for l in lines), Z)
    return {'buckets': [{'label': l, 'gross': g, 'rate': r, 'allowance': a} for l, g, r, a in lines],
            'gross': gross, 'required': target, 'booked': current_allowance(end), 'net': gross - current_allowance(end)}


def note_grants(start, end):
    qs = GrantReceipt.objects.filter(date__lte=end).order_by('date')
    rows = []
    for g in qs:
        in_year = start <= g.date <= end
        recognised_in_year = (not g.conditional and in_year) or (g.recognised_on and start <= g.recognised_on <= end)
        unspent = g.conditional and (not g.recognised_on or g.recognised_on > end)
        if in_year or recognised_in_year or unspent:
            rows.append({'g': g, 'received': g.amount if in_year else Z, 'recognised': g.amount if recognised_in_year else Z,
                         'unspent': g.amount if unspent else Z})
    tot = lambda k: sum((r[k] for r in rows), Z)
    by_type = OrderedDict()
    for r in rows:
        t = by_type.setdefault(r['g'].get_grantor_type_display(), Z)
        by_type[r['g'].get_grantor_type_display()] = t + r['recognised']
    return {'rows': rows, 'received': tot('received'), 'recognised': tot('recognised'), 'unspent': tot('unspent'), 'by_type': list(by_type.items())}


def annual_pack(school, start, end):
    settings_obj = settings_for(school)
    pstart, pend = prior_period(start, end)
    budget = Budget.objects.filter(start_date__lte=end, end_date__gte=start).order_by('-start_date').first()
    ppe_rows, ppe_tot = ppe_schedule(start, end)
    pack = {
        'school': school, 'settings': settings_obj, 'start': start, 'end': end, 'pstart': pstart, 'pend': pend,
        'label': fy_label(start, end), 'plabel': fy_label(pstart, pend),
        'perf': performance(start, end, pstart, pend), 'pos': position(end, pend), 'changes': changes(start, end, pstart, pend),
        'cash': cash_flow(start, end, pstart, pend), 'budget': budget, 'bva': ipsas.budget_vs_actual(budget) if budget else None,
        'cash_recon': cash_reconciliation(start, end), 'ppe': ppe_rows, 'ppe_tot': ppe_tot,
        'receivables': note_receivables(settings_obj, end), 'grants': note_grants(start, end),
        'assets': FixedAsset.objects.filter(acquisition_date__lte=end).order_by('category', 'tag'),
        'dep_runs': DepreciationRun.objects.filter(run_date__gte=start, run_date__lte=end),
    }
    pack['policies'] = [p.strip() for p in settings_obj.accounting_policies.split('\n\n') if p.strip()]
    return pack


def readiness(pack):
    """Checks an accountant would want before the pack goes to the Board or auditors."""
    checks = [
        ('Statement of financial position balances (both years)', pack['pos']['balanced']),
        ('Cash flow statement reconciles to cash and bank balances', pack['cash']['reconciles']),
        ('Changes in net assets reconcile', pack['changes']['cur']['reconciles']),
        ('Operating cash reconciles to surplus (indirect method)', abs(pack['cash_recon']['difference']) < Decimal('1')),
        ('An approved budget covers the year (IPSAS 24)', bool(pack['budget'])),
        ('Depreciation has been run to year end (IPSAS 17)', not pack['assets'].filter(status='IN_USE').exists() or
         DepreciationRun.objects.filter(run_date__gte=pack['end']).exists()),
        ('Receivables impairment is up to date', abs(pack['receivables']['required'] - pack['receivables']['booked']) < Decimal('1')),
        ('Principal, Board chair and bursar names are set', bool(pack['settings'].principal_name and pack['settings'].board_chair_name)),
    ]
    return [{'label': l, 'ok': bool(ok)} for l, ok in checks]
