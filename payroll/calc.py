"""Kenyan monthly pay calculation (gross → NSSF, SHIF, housing levy, PAYE → net)."""
from decimal import Decimal, ROUND_HALF_UP

Z = Decimal('0')


def q(x):
    return Decimal(x).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def paye_on(taxable, bands):
    tax, left = Z, Decimal(taxable)
    for width, rate in bands:
        if left <= 0:
            break
        part = left if width in (None, '', 0) else min(left, Decimal(str(width)))
        tax += part * Decimal(str(rate)) / 100
        left -= part
    return q(tax)


def nssf_on(gross, s):
    pensionable = min(gross, s.nssf_upper_limit)
    return q(pensionable * s.nssf_rate / 100)


def _fixed(slip, key, profile_value):
    """This month's entered amount, else the person's standing amount, else None (= calculate)."""
    ov = (slip.overrides or {}).get(key)
    if ov not in (None, ''):
        return q(max(Decimal(str(ov)), Z))
    if profile_value is not None:
        return q(max(Decimal(profile_value), Z))
    return None


def compute(slip, s):
    """Fill the money fields of a Payslip from basic, allowances and deductions.

    PAYE, SHA/SHIF, NSSF and NHIF can each be entered as a fixed amount (0 or more) on the person's pay details or for one
    month on the payslip; otherwise they are calculated from the statutory rates.
    """
    p = slip.profile
    allowances = list(slip.allowances) + list(slip.extra_allowances or [])
    deductions = list(slip.other_deductions) + list(slip.extra_deductions or [])
    gross = q(Decimal(slip.basic) + sum((Decimal(str(a['amount'])) for a in allowances), Z))
    non_taxable = sum((Decimal(str(a['amount'])) for a in allowances if not a.get('taxable', True)), Z)
    nssf = _fixed(slip, 'nssf', p.nssf_amount)
    if nssf is None:
        nssf = nssf_on(gross, s) if p.apply_nssf else Z
    shif = _fixed(slip, 'shif', p.shif_amount)
    if shif is None:
        shif = q(max(gross * s.shif_rate / 100, s.shif_minimum)) if p.apply_shif and gross > 0 else Z
    nhif = _fixed(slip, 'nhif', p.nhif_amount) or Z
    ahl = q(gross * s.housing_levy_rate / 100) if p.apply_housing_levy else Z
    taxable = gross - non_taxable - ((nssf + shif + ahl) if s.deduct_before_paye else nssf)
    taxable = q(max(taxable, Z))
    paye = _fixed(slip, 'paye', p.paye_amount)
    if paye is None:
        tax = paye_on(taxable, s.paye_bands or []) if p.apply_paye else Z
        relief = min(tax, s.personal_relief) if p.apply_paye else Z
        paye = q(tax - relief)
    else:
        tax, relief = paye, Z
    others = sum((Decimal(str(d['amount'])) for d in deductions), Z)
    total = q(nssf + shif + nhif + ahl + paye + others)
    slip.gross, slip.nssf, slip.shif, slip.nhif, slip.housing_levy = gross, nssf, shif, nhif, ahl
    slip.taxable_pay, slip.tax_before_relief, slip.relief, slip.paye = taxable, tax, relief, paye
    slip.total_deductions, slip.net = total, q(gross - total)
    slip.employer_nssf, slip.employer_housing_levy = nssf, ahl
    return slip
