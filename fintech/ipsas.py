"""IPSAS-format financial statements built from posted general-ledger lines.

Statements produced (accrual basis):
  1. Statement of Financial Performance (IPSAS 1)
  2. Statement of Financial Position (IPSAS 1)
  3. Statement of Changes in Net Assets (IPSAS 1)
  4. Cash Flow Statement — direct method (IPSAS 2)
  5. Statement of Comparison of Budget and Actual Amounts (IPSAS 24)

These are presentation formats. The figures are only as good as the account mapping, opening
balances and postings; a qualified accountant must review them before submission.
"""
from collections import OrderedDict, defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum, Q

from school.models import LedgerAccount, JournalLine, FeeCharge, Payment

ZERO = Decimal('0.00')

LABELS = dict(LedgerAccount.IPSAS_CATEGORY)
CURRENT_ASSETS = ['CASH', 'RECEIVABLE_EXCHANGE', 'RECEIVABLE_NONEXCHANGE', 'INVENTORY', 'PREPAYMENT']
NONCURRENT_ASSETS = ['PPE', 'INTANGIBLE']
CURRENT_LIABILITIES = ['PAYABLE', 'DEFERRED_REVENUE', 'UNSPENT_GRANTS', 'PROVISION']
NONCURRENT_LIABILITIES = ['BORROWING']
NET_ASSETS = ['CAPITAL_FUND', 'RESERVE', 'ACCUMULATED_SURPLUS']
REVENUE = ['REV_NONEXCHANGE', 'REV_EXCHANGE']
EXPENSES = ['EXP_EMPLOYEE', 'EXP_GOODS', 'EXP_REPAIRS', 'EXP_DEPRECIATION', 'EXP_FINANCE', 'EXP_OTHER']


def _code(acct):
    try:
        return int(''.join(c for c in acct.code if c.isdigit())[:4] or 0)
    except ValueError:
        return 0


def category_for(acct):
    if acct.ipsas_category:
        return acct.ipsas_category
    c, name, t = _code(acct), acct.name.lower(), acct.account_type
    if t == 'ASSET':
        if 'depreciation' in name or 1500 <= c < 1900:
            return 'PPE'
        if 1900 <= c < 2000:
            return 'INTANGIBLE'
        if c < 1100 or any(w in name for w in ('cash', 'bank', 'm-pesa', 'mpesa')):
            return 'CASH'
        if 1150 <= c < 1200 or 'capitation' in name or 'grant' in name:
            return 'RECEIVABLE_NONEXCHANGE'
        if 1200 <= c < 1300 or 'prepay' in name or 'deposit' in name:
            return 'PREPAYMENT'
        if 1300 <= c < 1500 or 'inventor' in name or 'stock' in name:
            return 'INVENTORY'
        return 'RECEIVABLE_EXCHANGE'
    if t == 'LIABILITY':
        if 2150 <= c < 2160 or 'unspent' in name:
            return 'UNSPENT_GRANTS'
        if 2100 <= c < 2200 or 'advance' in name or 'deferred' in name:
            return 'DEFERRED_REVENUE'
        if 2200 <= c < 2500 or 'provision' in name:
            return 'PROVISION'
        if c >= 2500 or 'loan' in name or 'borrow' in name:
            return 'BORROWING'
        return 'PAYABLE'
    if t == 'EQUITY':
        if 3100 <= c < 3200 or 'reserve' in name:
            return 'RESERVE'
        if c >= 3200 or 'capital' in name:
            return 'CAPITAL_FUND'
        return 'ACCUMULATED_SURPLUS'
    if t == 'INCOME':
        if (4200 <= c < 4500) or any(w in name for w in ('grant', 'capitation', 'donation', 'bursary', 'transfer from')):
            return 'REV_NONEXCHANGE'
        return 'REV_EXCHANGE'
    # EXPENSE
    if 'depreciation' in name or 'amortis' in name or 5700 <= c < 5800:
        return 'EXP_DEPRECIATION'
    if 'bank charge' in name or 'interest' in name or 5800 <= c < 5900:
        return 'EXP_FINANCE'
    if c < 5100 or any(w in name for w in ('salary', 'salaries', 'staff', 'wage', 'nssf', 'nhif', 'shif')):
        return 'EXP_EMPLOYEE'
    if 5300 <= c < 5400 or 'repair' in name or 'maintenance' in name:
        return 'EXP_REPAIRS'
    return 'EXP_GOODS'


def _natural(acct, debit, credit):
    """Balance in the account's natural direction (assets/expenses = debit positive)."""
    return (debit - credit) if acct.account_type in ('ASSET', 'EXPENSE') else (credit - debit)


def balances(start=None, end=None):
    """{account: natural balance} for posted lines in [start, end]."""
    lines = JournalLine.objects.filter(entry__status__in=['POSTED', 'REVERSED'])
    if start:
        lines = lines.filter(entry__entry_date__gte=start)
    if end:
        lines = lines.filter(entry__entry_date__lte=end)
    sums = {r['account']: (r['dr'] or ZERO, r['cr'] or ZERO) for r in lines.values('account').annotate(dr=Sum('debit'), cr=Sum('credit'))}
    out = OrderedDict()
    for acct in LedgerAccount.objects.filter(pk__in=sums.keys()).order_by('code'):
        dr, cr = sums[acct.pk]
        out[acct] = _natural(acct, dr, cr)
    return out


def _group(bal, categories):
    groups = OrderedDict((c, {'label': LABELS.get(c, c), 'accounts': [], 'total': ZERO}) for c in categories)
    for acct, amount in bal.items():
        cat = category_for(acct)
        if cat in groups and amount:
            groups[cat]['accounts'].append({'account': acct, 'amount': amount})
            groups[cat]['total'] += amount
    return [dict(code=c, **g) for c, g in groups.items() if g['accounts']]


def student_credit_balances(end):
    """Fees paid in advance (student credit balances) as at `end` — a liability, not negative receivables."""
    charges = defaultdict(lambda: ZERO)
    for r in FeeCharge.objects.filter(created_at__date__lte=end).values('student').annotate(t=Sum('amount')):
        charges[r['student']] = r['t'] or ZERO
    advance = ZERO
    for r in Payment.objects.filter(status='ACTIVE', payment_date__lte=end).values('student').annotate(t=Sum('amount')):
        surplus = (r['t'] or ZERO) - charges.get(r['student'], ZERO)
        if surplus > 0:
            advance += surplus
    return advance


def financial_performance(start, end):
    bal = balances(start, end)
    revenue = _group(bal, REVENUE)
    expenses = _group(bal, EXPENSES)
    total_rev = sum((g['total'] for g in revenue), ZERO)
    total_exp = sum((g['total'] for g in expenses), ZERO)
    return {'revenue': revenue, 'expenses': expenses, 'total_revenue': total_rev, 'total_expenses': total_exp,
            'surplus': total_rev - total_exp}


def financial_position(end):
    bal = balances(None, end)
    advance = student_credit_balances(end)
    current_assets = _group(bal, CURRENT_ASSETS)
    current_liabilities = _group(bal, CURRENT_LIABILITIES)
    if advance > 0:
        # Present student credits gross: add back to receivables, show as deferred revenue.
        _bump(current_assets, 'RECEIVABLE_EXCHANGE', advance, 'Add back: fees paid in advance (shown under liabilities)')
        _bump(current_liabilities, 'DEFERRED_REVENUE', advance, 'Fees paid in advance by learners')
    noncurrent_assets = _group(bal, NONCURRENT_ASSETS)
    noncurrent_liabilities = _group(bal, NONCURRENT_LIABILITIES)
    equity = _group(bal, NET_ASSETS)
    cumulative = sum((v for a, v in bal.items() if a.account_type == 'INCOME'), ZERO) - sum((v for a, v in bal.items() if a.account_type == 'EXPENSE'), ZERO)
    t = lambda groups: sum((g['total'] for g in groups), ZERO)
    total_assets = t(current_assets) + t(noncurrent_assets)
    total_liabilities = t(current_liabilities) + t(noncurrent_liabilities)
    net_assets = t(equity) + cumulative
    return {'current_assets': current_assets, 'noncurrent_assets': noncurrent_assets, 'current_liabilities': current_liabilities,
            'noncurrent_liabilities': noncurrent_liabilities, 'equity': equity, 'surplus_to_date': cumulative,
            'total_current_assets': t(current_assets), 'total_noncurrent_assets': t(noncurrent_assets),
            'total_current_liabilities': t(current_liabilities), 'total_noncurrent_liabilities': t(noncurrent_liabilities),
            'total_assets': total_assets, 'total_liabilities': total_liabilities, 'net_assets': net_assets,
            'balanced': (total_assets - total_liabilities) == net_assets, 'student_advance': advance}


def _bump(groups, code, amount, label):
    for g in groups:
        if g['code'] == code:
            g['accounts'].append({'account': None, 'label': label, 'amount': amount})
            g['total'] += amount
            return
    groups.append({'code': code, 'label': LABELS.get(code, code), 'accounts': [{'account': None, 'label': label, 'amount': amount}], 'total': amount})


def changes_in_net_assets(start, end):
    opening = financial_position(start - timedelta(days=1))['net_assets'] if start else ZERO
    perf = financial_performance(start, end)
    bal = balances(start, end)
    contributions = sum((v for a, v in bal.items() if a.account_type == 'EQUITY'), ZERO)
    closing = financial_position(end)['net_assets']
    return {'opening': opening, 'surplus': perf['surplus'], 'other_movements': contributions, 'closing': closing,
            'reconciles': opening + perf['surplus'] + contributions == closing}


CASHFLOW_BUCKETS = OrderedDict([
    ('op_fees', ('operating', 'Receipts', 'Fees and other charges received from learners')),
    ('op_grants', ('operating', 'Receipts', 'Government capitation, grants and donations')),
    ('op_other_in', ('operating', 'Receipts', 'Other receipts')),
    ('op_employees', ('operating', 'Payments', 'Payments to employees')),
    ('op_suppliers', ('operating', 'Payments', 'Payments to suppliers and for goods and services')),
    ('op_finance', ('operating', 'Payments', 'Bank charges and finance costs')),
    ('inv', ('investing', '', 'Purchase / disposal of property, plant and equipment')),
    ('fin_borrow', ('financing', '', 'Borrowings received / repaid')),
    ('fin_capital', ('financing', '', 'Capital contributions')),
])


def _bucket(acct):
    if acct.code in ('4410', '5910'):
        return 'inv'  # gain / loss on disposal of assets: the proceeds are an investing cash flow
    if acct.code == '2150':
        return 'op_grants'  # conditional grants received (IPSAS 23 liability)
    cat = category_for(acct)
    if cat in ('REV_EXCHANGE', 'RECEIVABLE_EXCHANGE', 'DEFERRED_REVENUE'):
        return 'op_fees'
    if cat in ('REV_NONEXCHANGE', 'RECEIVABLE_NONEXCHANGE'):
        return 'op_grants'
    if cat == 'EXP_EMPLOYEE':
        return 'op_employees'
    if cat == 'EXP_FINANCE':
        return 'op_finance'
    if cat in ('EXP_GOODS', 'EXP_REPAIRS', 'EXP_OTHER', 'EXP_DEPRECIATION', 'PAYABLE', 'PREPAYMENT', 'INVENTORY', 'PROVISION'):
        return 'op_suppliers'
    if cat in ('PPE', 'INTANGIBLE'):
        return 'inv'
    if cat == 'BORROWING':
        return 'fin_borrow'
    if cat in ('CAPITAL_FUND', 'RESERVE', 'ACCUMULATED_SURPLUS'):
        return 'fin_capital'
    return 'op_other_in'


def cash_flow(start, end):
    cash_ids = {a.pk for a in LedgerAccount.objects.all() if category_for(a) == 'CASH'}
    lines = (JournalLine.objects.filter(entry__status__in=['POSTED', 'REVERSED'], entry__entry_date__gte=start, entry__entry_date__lte=end)
             .select_related('account').order_by('entry_id'))
    by_entry = defaultdict(list)
    for ln in lines:
        by_entry[ln.entry_id].append(ln)
    buckets = defaultdict(lambda: ZERO)
    for entry_lines in by_entry.values():
        if not any(l.account_id in cash_ids for l in entry_lines):
            continue
        for l in entry_lines:
            if l.account_id in cash_ids:
                continue  # transfers between cash accounts net to nothing
            buckets[_bucket(l.account)] += (l.credit - l.debit)  # credit to a non-cash account = cash in
    rows = OrderedDict((k, {'section': s, 'kind': kind, 'label': label, 'amount': buckets.get(k, ZERO)})
                       for k, (s, kind, label) in CASHFLOW_BUCKETS.items())
    sec = lambda name: sum((r['amount'] for r in rows.values() if r['section'] == name), ZERO)
    opening = _cash_balance(cash_ids, start - timedelta(days=1))
    closing = _cash_balance(cash_ids, end)
    net = sec('operating') + sec('investing') + sec('financing')
    return {'rows': list(rows.values()), 'operating': sec('operating'), 'investing': sec('investing'), 'financing': sec('financing'),
            'net': net, 'opening': opening, 'closing': closing, 'reconciles': opening + net == closing}


def _cash_balance(cash_ids, as_at):
    agg = JournalLine.objects.filter(account_id__in=cash_ids, entry__status__in=['POSTED', 'REVERSED'], entry__entry_date__lte=as_at).aggregate(dr=Sum('debit'), cr=Sum('credit'))
    return (agg['dr'] or ZERO) - (agg['cr'] or ZERO)


def budget_vs_actual(budget):
    bal = balances(budget.start_date, budget.end_date)
    actual_by_id = {a.pk: v for a, v in bal.items()}
    sections = {'INCOME': [], 'EXPENSE': []}
    budgeted_ids = set()
    for line in budget.lines.select_related('account'):
        actual = actual_by_id.get(line.account_id, ZERO)
        budgeted_ids.add(line.account_id)
        final = line.amount
        sections[line.account.account_type].append({
            'account': line.account, 'original': line.original_amount, 'final': final, 'actual': actual,
            'variance': final - actual, 'pct': (actual / final * 100).quantize(Decimal('0.1')) if final else None})
    for acct, actual in bal.items():  # actuals with no budget line still appear (IPSAS 24 completeness)
        if acct.pk not in budgeted_ids and acct.account_type in sections and actual:
            sections[acct.account_type].append({'account': acct, 'original': ZERO, 'final': ZERO, 'actual': actual,
                                                'variance': -actual, 'pct': None, 'unbudgeted': True})
    tot = lambda rows, k: sum((r[k] for r in rows), ZERO)
    out = {}
    for key, rows in sections.items():
        rows.sort(key=lambda r: r['account'].code)
        out[key.lower()] = {'rows': rows, 'original': tot(rows, 'original'), 'final': tot(rows, 'final'), 'actual': tot(rows, 'actual'),
                            'variance': tot(rows, 'variance')}
    out['net_final'] = out['income']['final'] - out['expense']['final']
    out['net_actual'] = out['income']['actual'] - out['expense']['actual']
    return out
