"""Statutory return files made from an approved or draft payroll run, as CSV for upload to each authority's portal:
KRA P10 (PAYE), NSSF, SHA (SHIF) and the Affordable Housing Levy. Column order follows the usual portal templates; always compare
with the template currently on the portal before uploading, because the authorities change them."""
import csv

from django.http import HttpResponse

KINDS = {
    'p10': ('P10-PAYE', 'KRA P10 (PAYE)'),
    'nssf': ('NSSF-return', 'NSSF return'),
    'shif': ('SHA-SHIF-return', 'SHA (SHIF) return'),
    'ahl': ('Housing-levy-return', 'Housing levy return'),
}


def _names(full):
    parts = (full or '').split()
    return (parts[-1], ' '.join(parts[:-1])) if len(parts) > 1 else (full or '', '')


def _f(v):
    return f'{float(v or 0):.2f}'


def rows(kind, slips):
    out = []
    for s in slips:
        p, staff = s.profile, s.profile.staff
        surname, other = _names(staff.full_name)
        allowances = s.gross - s.basic
        if kind == 'p10':
            out.append([p.kra_pin, staff.full_name, 'Resident', 'Primary Employee', _f(s.basic), '0.00', '0.00', '0.00', '0.00', '0.00', '0.00', _f(allowances), _f(s.gross), '0.00', '0.00', '0.00',
                        _f(s.gross), '', '0.00', '0.00', '0.00', '0.00', _f(s.gross), '0.00', _f(s.nssf), '0.00', '0.00', '0.00', '0.00', _f(s.taxable_pay), _f(s.tax_before_relief), _f(s.relief), '0.00', _f(s.paye), '0.00'])
        elif kind == 'nssf':
            out.append([staff.staff_number, surname, other, p.id_number, p.kra_pin, p.nssf_number, _f(s.gross), '0.00', _f(s.nssf), _f(s.employer_nssf), _f(s.nssf + s.employer_nssf)])
        elif kind == 'shif':
            out.append([p.id_number, staff.full_name, p.shif_number, _f(s.gross), _f(s.shif)])
        elif kind == 'ahl':
            out.append([p.kra_pin, staff.full_name, p.id_number, _f(s.gross), _f(s.housing_levy), _f(s.employer_housing_levy), _f(s.housing_levy + s.employer_housing_levy)])
    return out


HEADERS = {
    'p10': ['PIN of Employee', 'Name of Employee', 'Residential Status', 'Type of Employee', 'Basic Salary', 'Housing Allowance', 'Transport Allowance', 'Leave Pay', 'Over Time Allowance',
            'Directors Fee', 'Lump Sum Payment', 'Other Allowance', 'Total Cash Pay', 'Value of Car Benefit', 'Other Non Cash Benefit', 'Total Non Cash Pay', 'Global Income', 'Type of Housing',
            'Rent of House / Market Value', 'Computed Rent', 'Rent Recovered from Employee', 'Net Value of Housing', 'Total Gross Pay', '30% of Cash Pay', 'Actual Contribution', 'Permissible Limit',
            'Mortgage Interest', 'Deposit on Home Ownership Saving Plan', 'Amount of Benefit', 'Taxable Pay', 'Tax Payable', 'Monthly Personal Relief', 'Amount of Insurance Relief', 'PAYE Tax', 'Self Assessed PAYE Tax'],
    'nssf': ['Payroll number', 'Surname', 'Other names', 'ID number', 'KRA PIN', 'NSSF number', 'Gross pay', 'Voluntary contribution', 'Employee contribution', 'Employer contribution', 'Total contribution'],
    'shif': ['ID number', 'Name', 'SHA member number', 'Gross pay', 'SHIF contribution'],
    'ahl': ['KRA PIN', 'Name', 'ID number', 'Gross pay', 'Employee levy', 'Employer levy', 'Total levy'],
}


def csv_response(kind, run, slips):
    stem, _ = KINDS[kind]
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = f'attachment; filename="{stem}-{run.year}-{run.month:02d}.csv"'
    w = csv.writer(resp)
    w.writerow(HEADERS[kind])
    w.writerows(rows(kind, slips))
    return resp


def totals(slips):
    """Figures for the run page: what is due to each authority this month."""
    z = lambda f: sum((f(s) for s in slips), 0)
    return {'paye': z(lambda s: s.paye), 'nssf': z(lambda s: s.nssf + s.employer_nssf), 'shif': z(lambda s: s.shif), 'ahl': z(lambda s: s.housing_levy + s.employer_housing_levy)}
