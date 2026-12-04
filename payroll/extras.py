"""Payroll extras: staff loans ledger, P9 annual tax deduction cards, and bank / M-Pesa bulk-payment files."""
import calendar
import csv
import io
from collections import defaultdict
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.http import HttpResponse, Http404
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from school.access_control import permission_required, request_has_permission
from school.simple_page import page, style, badge, link, button, money, DateInput
from .models import PayProfile, PayrollRun, Payslip, StaffLoan, LoanRepayment
from django.utils.safestring import mark_safe

Z = Decimal('0')
NAV = [('payroll_home', 'Monthly payroll'), ('payroll_staff', 'Staff pay details'), ('payroll_loans', 'Staff loans'), ('payroll_p9', 'P9 forms'),
       ('payroll_settings', 'Statutory rates')]


# ------------------------------------------------------------------ loans
def record_loan_deductions(run):
    """When a payroll is paid, every loan instalment on its payslips becomes a repayment in the loans ledger (once)."""
    when = timezone.datetime(run.year, run.month, calendar.monthrange(run.year, run.month)[1]).date()
    made = 0
    for slip in run.payslips.all():
        for d in list(slip.other_deductions or []) + list(slip.extra_deductions or []):
            lid = d.get('loan')
            if not lid:
                continue
            loan = StaffLoan.objects.filter(pk=lid).first()
            if not loan or LoanRepayment.objects.filter(loan=loan, run=run).exists():
                continue
            LoanRepayment.objects.create(loan=loan, run=run, date=when, amount=Decimal(str(d['amount'])), source='PAYROLL', note=run.label)
            made += 1
            if loan.balance <= 0:
                loan.status = 'CLEARED'
                loan.save(update_fields=['status', 'updated_at'])
    return made


class LoanForm(forms.ModelForm):
    class Meta:
        model = StaffLoan
        fields = ['profile', 'kind', 'description', 'principal', 'interest', 'instalment', 'issued_on', 'start']
        widgets = {'start': DateInput(), 'issued_on': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['profile'].queryset = PayProfile.objects.filter(active=True).select_related('staff').order_by('staff__full_name')
        self.fields['profile'].label = 'Staff member'
        self.fields['profile'].label_from_instance = lambda p: p.staff.full_name
        self.fields['start'].initial = timezone.localdate()
        style(self)

    def clean(self):
        c = super().clean()
        if c.get('principal') is not None and c['principal'] <= 0:
            self.add_error('principal', 'Enter the amount lent.')
        if c.get('instalment') is not None and c['instalment'] <= 0:
            self.add_error('instalment', 'Enter the monthly instalment.')
        return c


class RepayForm(forms.ModelForm):
    class Meta:
        model = LoanRepayment
        fields = ['date', 'amount', 'source', 'note']
        widgets = {'date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['source'].choices = [c for c in LoanRepayment.SOURCE if c[0] != 'PAYROLL']
        self.fields['date'].initial = timezone.localdate()
        style(self)


@permission_required('payroll.view')
def loans(request):
    can = request_has_permission(request, 'payroll.manage')
    form = LoanForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        loan = form.save(commit=False)
        loan.approved_by = request.user
        loan.save()
        months = -(-loan.total // loan.instalment)
        messages.success(request, f'{loan} for {loan.profile.staff.full_name}: KES {loan.total:,.2f}, about {months} monthly deductions from {loan.start:%B %Y}.')
        return redirect('payroll_loans')
    st = request.GET.get('status', 'ACTIVE')
    qs = StaffLoan.objects.select_related('profile__staff').prefetch_related('repayments')
    if st in dict(StaffLoan.STATUS):
        qs = qs.filter(status=st)
    rows = [[link(reverse('payroll_loan', args=[l.pk]), l.profile.staff.full_name, 'fw-semibold'), str(l), l.start.strftime('%b %Y'), money(l.total), money(l.instalment),
             money(l.repaid), money(l.balance), badge(l.get_status_display(), {'ACTIVE': 'info', 'CLEARED': 'ok', 'STOPPED': 'muted'}[l.status])] for l in qs]
    active = [l for l in StaffLoan.objects.filter(status='ACTIVE').prefetch_related('repayments')]
    kpis = [('Active loans', len(active)), ('Outstanding (KES)', f'{sum((l.balance for l in active), Z):,.0f}'),
            ('Monthly recovery (KES)', f'{sum((min(l.instalment, l.balance) for l in active), Z):,.0f}'), ('Cleared', StaffLoan.objects.filter(status='CLEARED').count())]
    tabs = ''.join(f'<a class="{"on" if st == k else ""}" href="?status={k}">{v}</a>' for k, v in StaffLoan.STATUS + [('all', 'All')])
    return page(request, kicker='Payroll', title='Staff loans & advances', intro='Instalments are deducted automatically on each payroll and written to this ledger when the payroll is marked paid.',
                nav=NAV, active='payroll_loans', kpis=kpis, extra_html=f'<nav class="an-tabs" style="border:0;margin-bottom:8px">{tabs}</nav>',
                table={'headers': ['Staff', 'Loan', 'From', 'Total', 'Instalment', 'Repaid', 'Balance', 'Status'], 'rows': rows, 'numeric': {3, 4, 5, 6}, 'empty': 'No loans.'},
                form=form, form_title='Issue a loan / advance', form_submit='Save loan')


@permission_required('payroll.view')
def loan_detail(request, pk):
    loan = get_object_or_404(StaffLoan.objects.select_related('profile__staff'), pk=pk)
    can = request_has_permission(request, 'payroll.manage')
    form = RepayForm(request.POST if request.POST.get('form') == 'repay' else None) if can else None
    if request.method == 'POST' and can:
        if request.POST.get('form') == 'repay' and form.is_valid():
            r = form.save(commit=False)
            r.loan = loan
            r.save()
            if loan.balance <= 0:
                loan.status = 'CLEARED'
                loan.save(update_fields=['status', 'updated_at'])
            messages.success(request, f'Repayment of KES {r.amount:,.2f} recorded. Balance KES {loan.balance:,.2f}.')
            return redirect('payroll_loan', pk=loan.pk)
        if request.POST.get('status') in ('ACTIVE', 'STOPPED'):
            loan.status = request.POST['status']
            loan.save(update_fields=['status', 'updated_at'])
            messages.success(request, f'Loan {loan.get_status_display().lower()}.')
            return redirect('payroll_loan', pk=loan.pk)
    bal, rows = loan.total, []
    for r in loan.repayments.select_related('run'):
        bal -= r.amount
        rows.append([r.date.strftime('%d %b %Y'), r.get_source_display(), r.note or (r.run.label if r.run else ''), money(r.amount), money(max(bal, Z))])
    csrf = get_token(request)
    side = ''
    if can and loan.status in ('ACTIVE', 'STOPPED'):
        nxt = 'STOPPED' if loan.status == 'ACTIVE' else 'ACTIVE'
        side = (f'<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="status" value="{nxt}">'
                f'<p class="small muted mb-2">{"Pause deductions (e.g. unpaid leave)." if nxt == "STOPPED" else "Resume monthly deductions."}</p>'
                f'<button class="btn btn-soft btn-sm">{"Stop deductions" if nxt == "STOPPED" else "Resume deductions"}</button></form>')
    return page(request, kicker='Staff loan', title=f'{loan.profile.staff.full_name} — {escape(str(loan))}',
                intro=mark_safe(f'Principal KES {loan.principal:,.2f} + interest KES {loan.interest:,.2f} = <b>KES {loan.total:,.2f}</b> · instalment KES {loan.instalment:,.2f} from {loan.start:%B %Y} · status {loan.get_status_display()}'),
                nav=NAV, active='payroll_loans', kpis=[('Total', money(loan.total)), ('Repaid', money(loan.repaid)), ('Balance', money(loan.balance), '#b45309')],
                table={'title': 'Ledger', 'headers': ['Date', 'Source', 'Note', 'Amount', 'Balance'], 'rows': rows, 'numeric': {3, 4}, 'empty': 'No repayments yet.'},
                form=form, form_title='Record a direct repayment', form_submit='Record', form_hidden={'form': 'repay'}, side_html=side)


# ------------------------------------------------------------------ P9
def _p9_rows(profile, year):
    slips = {s.run.month: s for s in Payslip.objects.filter(profile=profile, run__year=year, run__status__in=['APPROVED', 'PAID']).select_related('run')}
    rows = []
    for m in range(1, 13):
        s = slips.get(m)
        if s:
            rows.append({'month': calendar.month_name[m], 'basic': s.basic, 'benefits': s.gross - s.basic, 'gross': s.gross, 'nssf': s.nssf, 'shif': s.shif,
                         'ahl': s.housing_levy, 'taxable': s.taxable_pay, 'tax': s.tax_before_relief, 'relief': s.relief, 'paye': s.paye})
        else:
            rows.append({'month': calendar.month_name[m], **{k: Z for k in ('basic', 'benefits', 'gross', 'nssf', 'shif', 'ahl', 'taxable', 'tax', 'relief', 'paye')}})
    totals = {k: sum((r[k] for r in rows), Z) for k in rows[0] if k != 'month'}
    return rows, totals


def p9_pdf(profiles, year, school):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm, title=f'P9 {year}')
    ss = getSampleStyleSheet()
    story = []
    cols = [('basic', 'Basic salary\nA'), ('benefits', 'Benefits /\nallowances B'), ('gross', 'Gross pay\nD'), ('nssf', 'Retirement\n(NSSF) E'),
            ('shif', 'SHIF'), ('ahl', 'Housing\nlevy'), ('taxable', 'Chargeable\npay H'), ('tax', 'Tax charged\nJ'), ('relief', 'Personal\nrelief K'), ('paye', 'PAYE tax\nL = J − K')]
    for i, p in enumerate(profiles):
        rows, tot = _p9_rows(p, year)
        story += [Paragraph('<b>KENYA REVENUE AUTHORITY — DOMESTIC TAXES DEPARTMENT</b>', ss['Normal']),
                  Paragraph(f'<b>TAX DEDUCTION CARD (P9A) — YEAR {year}</b>', ss['Heading3']),
                  Table([[f'Employer: {school.name}', f"Employer's PIN: {getattr(school, 'kra_pin', '') or '______________'}"],
                         [f"Employee: {p.staff.full_name}", f"Employee's PIN: {p.kra_pin or '______________'}"],
                         [f'Staff no.: {p.staff.staff_number}   ID: {p.id_number or "—"}', f'Designation: {p.designation or p.get_category_display()}']],
                        colWidths=[138 * mm, 138 * mm], style=[('FONT', (0, 0), (-1, -1), 'Helvetica', 8.5)]), Spacer(1, 4)]
        data = [['Month'] + [c[1] for c in cols]]
        for r in rows:
            data.append([r['month']] + [f'{r[k]:,.2f}' for k, _ in cols])
        data.append(['TOTALS'] + [f'{tot[k]:,.2f}' for k, _ in cols])
        t = Table(data, repeatRows=1, colWidths=[24 * mm] + [25 * mm] * len(cols))
        t.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 8), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 7.5), ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 8),
                               ('GRID', (0, 0), (-1, -1), 0.3, colors.grey), ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2e8f0')),
                               ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#f1f5f9')), ('ALIGN', (1, 0), (-1, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
        story += [t, Spacer(1, 6),
                  Paragraph(f'Total chargeable pay: KES {tot["taxable"]:,.2f} · Total tax (PAYE) deducted: <b>KES {tot["paye"]:,.2f}</b>. '
                            'Figures from approved/paid payrolls in ElimuSuite. Attach to the employee\'s iTax return.', ss['Normal']),
                  Spacer(1, 14), Paragraph('Employer signature & stamp: ______________________________ &nbsp;&nbsp; Date: ______________', ss['Normal'])]
        if i < len(profiles) - 1:
            story.append(PageBreak())
    doc.build(story or [Paragraph('No staff.', ss['Normal'])])
    return buf.getvalue()


@permission_required('payroll.view')
def p9(request):
    years = sorted(set(PayrollRun.objects.values_list('year', flat=True)), reverse=True) or [timezone.localdate().year]
    try:
        year = int(request.GET.get('year') or years[0])
    except ValueError:
        year = years[0]
    profiles = PayProfile.objects.filter(payslips__run__year=year, payslips__run__status__in=['APPROVED', 'PAID']).select_related('staff').distinct().order_by('staff__full_name')
    one = request.GET.get('profile')
    if request.GET.get('pdf'):
        chosen = [p for p in profiles if not one or str(p.pk) == one]
        if not chosen:
            raise Http404
        r = HttpResponse(p9_pdf(chosen, year, request.current_school), content_type='application/pdf')
        r['Content-Disposition'] = f'inline; filename="P9-{year}{"-" + chosen[0].staff.staff_number if one else ""}.pdf"'
        return r
    rows = []
    for p in profiles:
        _, t = _p9_rows(p, year)
        rows.append([p.staff.full_name, p.kra_pin or badge('PIN missing', 'warn'), money(t['gross']), money(t['taxable']), money(t['paye']),
                     button(f'?year={year}&pdf=1&profile={p.pk}', 'P9 PDF')])
    ytabs = ''.join(f'<a class="{"on" if y == year else ""}" href="?year={y}">{y}</a>' for y in years)
    return page(request, kicker='Payroll', title=f'P9 tax deduction cards — {year}', intro='One P9A per employee from approved and paid payrolls. Give each employee theirs for the iTax return.',
                nav=NAV, active='payroll_p9', extra_html=f'<nav class="an-tabs" style="border:0;margin-bottom:8px">{ytabs}</nav>',
                actions=[(f'?year={year}&pdf=1', 'All P9s (one PDF)', 'btn btn-primary btn-sm', True)],
                table={'headers': ['Employee', 'KRA PIN', 'Gross pay', 'Chargeable pay', 'PAYE', ''], 'rows': rows, 'numeric': {2, 3, 4}, 'empty': f'No approved payroll in {year}.'})


# ------------------------------------------------------------------ bank / M-Pesa bulk files
def _wa(phone):
    d = ''.join(c for c in str(phone or '') if c.isdigit())
    if d.startswith('0') and len(d) == 10:
        d = '254' + d[1:]
    elif len(d) == 9:
        d = '254' + d
    return d


def bank_file(run, slips, school, kind):
    if run.status not in ('APPROVED', 'PAID'):
        raise Http404
    out = io.StringIO()
    w = csv.writer(out)
    ref = f'SAL{run.year}{run.month:02d}'
    narration = f'Salary {calendar.month_abbr[run.month]} {run.year}'
    total, n, missing = Z, 0, []
    if kind == 'eft':
        w.writerow(['Beneficiary name', 'Account number', 'Bank code', 'Branch code', 'Bank name', 'Branch', 'Amount', 'Currency', 'Reference', 'Narration', 'Staff number'])
        for s in slips:
            p = s.profile
            if p.payment_method != 'BANK' or s.net <= 0:
                continue
            if not p.account_number:
                missing.append(p.staff.full_name)
                continue
            w.writerow([p.staff.full_name, p.account_number, p.bank_code, p.branch_code, p.bank_name, p.bank_branch, f'{s.net:.2f}', 'KES', f'{ref}-{p.staff.staff_number}'[:20],
                        narration, p.staff.staff_number])
            total += s.net
            n += 1
    else:
        w.writerow(['Phone number', 'Amount', 'Name', 'ID number', 'Reference'])
        for s in slips:
            p = s.profile
            if p.payment_method != 'MPESA' or s.net <= 0:
                continue
            phone = _wa(p.mpesa_phone or p.staff.phone)
            if not phone:
                missing.append(p.staff.full_name)
                continue
            w.writerow([phone, f'{s.net:.0f}', p.staff.full_name, p.id_number, f'{ref}-{p.staff.staff_number}'[:20]])
            total += s.net
            n += 1
    w.writerow([])
    w.writerow(['TOTAL', f'{total:.2f}', f'{n} payments'] + ([f'Missing details: {"; ".join(missing)}'] if missing else []))
    r = HttpResponse('﻿' + out.getvalue(), content_type='text/csv; charset=utf-8')
    r['Content-Disposition'] = f'attachment; filename="{"bank-eft" if kind == "eft" else "mpesa-bulk"}-{run.year}-{run.month:02d}.csv"'
    return r
