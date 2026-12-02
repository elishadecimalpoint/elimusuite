"""Payslip PDFs (one per page, A5 portrait on A4) and the payroll register."""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak

SS = getSampleStyleSheet()
H = ParagraphStyle('h', parent=SS['Title'], fontSize=14, spaceAfter=2)
SM = ParagraphStyle('s', parent=SS['Normal'], fontSize=8.5, leading=11, textColor=colors.HexColor('#475467'))
N = ParagraphStyle('n', parent=SS['Normal'], fontSize=9.5, leading=12)


def m(x):
    return f'{x:,.2f}'


def _head(school, title):
    out = [Paragraph(school.name if school else 'School', H)]
    bits = [b for b in [getattr(school, 'address', ''), getattr(school, 'phone', ''), getattr(school, 'email', '')] if b]
    if bits:
        out.append(Paragraph(' · '.join(bits), SM))
    out.append(Paragraph(f'<b>{title}</b>', ParagraphStyle('t', parent=N, fontSize=11, spaceBefore=6, spaceAfter=6)))
    return out


def payslips_pdf(slips, school, settings):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title='Payslips')
    story = []
    for i, s in enumerate(slips):
        p = s.profile
        story += _head(school, f'PAYSLIP — {s.run.label.upper()}')
        info = [['Name', p.staff.full_name, 'Staff no.', p.staff.staff_number],
                ['Category', p.get_category_display(), 'Designation', p.designation or p.staff.role],
                ['KRA PIN', p.kra_pin or '—', 'NSSF / SHA', f'{p.nssf_number or "—"} / {p.shif_number or "—"}'],
                ['Paid by', p.get_payment_method_display(), 'Account', (f'{p.bank_name} {p.account_number}' if p.payment_method == 'BANK' else p.mpesa_phone) or '—']]
        t = Table(info, colWidths=[28 * mm, 58 * mm, 28 * mm, 60 * mm])
        t.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 9), ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#667085')),
                               ('TEXTCOLOR', (2, 0), (2, -1), colors.HexColor('#667085')), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
        story += [t, Spacer(1, 6)]
        earn = [['EARNINGS', 'KES'], ['Basic salary', m(s.basic)]]
        for a in list(s.allowances) + list(s.extra_allowances or []):
            earn.append([a['name'] + ('' if a.get('taxable', True) else ' (non-taxable)'), m(float(a['amount']))])
        ded = [['DEDUCTIONS', 'KES']]
        if s.nssf: ded.append(['NSSF', m(s.nssf)])
        if s.shif: ded.append(['SHA / SHIF', m(s.shif)])
        if s.nhif: ded.append(['NHIF', m(s.nhif)])
        if s.housing_levy: ded.append(['Affordable housing levy', m(s.housing_levy)])
        if s.paye or p.apply_paye or p.paye_amount is not None: ded.append(['PAYE', m(s.paye)])
        for d in list(s.other_deductions) + list(s.extra_deductions or []):
            ded.append([d['name'], m(float(d['amount']))])
        n = max(len(earn), len(ded))
        earn += [['', '']] * (n - len(earn))
        ded += [['', '']] * (n - len(ded))
        earn.append(['GROSS PAY', m(s.gross)])
        ded.append(['TOTAL DEDUCTIONS', m(s.total_deductions)])
        rows = [e + [''] + d for e, d in zip(earn, ded)]
        t = Table(rows, colWidths=[52 * mm, 28 * mm, 6 * mm, 60 * mm, 28 * mm])
        t.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 9), ('ALIGN', (1, 0), (1, -1), 'RIGHT'), ('ALIGN', (4, 0), (4, -1), 'RIGHT'),
                               ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#ecfdf3')), ('BACKGROUND', (3, 0), (4, 0), colors.HexColor('#fef3f2')),
                               ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                               ('LINEABOVE', (0, -1), (1, -1), 0.6, colors.black), ('LINEABOVE', (3, -1), (4, -1), 0.6, colors.black)]))
        story += [t, Spacer(1, 8)]
        net = Table([['NET PAY', f'KES {m(s.net)}']], colWidths=[146 * mm, 28 * mm + 0])
        net.setStyle(TableStyle([('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 12), ('ALIGN', (1, 0), (1, 0), 'RIGHT'),
                                 ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#eef4ff')), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
        story += [net, Spacer(1, 6),
                  Paragraph((f'Taxable pay {m(s.taxable_pay)} · Tax {m(s.tax_before_relief)} less personal relief {m(s.relief)} = PAYE {m(s.paye)}. '
                            if s.relief else f'Taxable pay {m(s.taxable_pay)} · PAYE {m(s.paye)}. ') +
                            f'Employer contributions: NSSF {m(s.employer_nssf)}, housing levy {m(s.employer_housing_levy)}.', SM)]
        if settings and settings.payslip_note:
            story.append(Paragraph(settings.payslip_note, SM))
        if i < len(slips) - 1:
            story.append(PageBreak())
    if not slips:
        story += _head(school, 'No payslips')
    doc.build(story)
    return buf.getvalue()


def register_pdf(run, slips, school):
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm)
    head = ['#', 'Name', 'Category', 'Basic', 'Allow.', 'Gross', 'NSSF', 'SHA', 'NHIF', 'Housing', 'PAYE', 'Other ded.', 'Net']
    rows = [head]
    tot = [0] * 10
    for i, s in enumerate(slips, 1):
        allow = s.gross - s.basic
        other = s.total_deductions - s.nssf - s.shif - s.nhif - s.housing_levy - s.paye
        vals = [s.basic, allow, s.gross, s.nssf, s.shif, s.nhif, s.housing_levy, s.paye, other, s.net]
        tot = [a + b for a, b in zip(tot, vals)]
        rows.append([i, s.profile.staff.full_name, s.profile.get_category_display()] + [m(v) for v in vals])
    rows.append(['', 'TOTAL', ''] + [m(v) for v in tot])
    t = Table(rows, repeatRows=1)
    t.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 8), ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#d0d5dd')),
                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f2f4f7')), ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                           ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'), ('ALIGN', (3, 0), (-1, -1), 'RIGHT')]))
    doc.build(_head(school, f'PAYROLL REGISTER — {run.label.upper()} ({run.get_status_display()})') + [t])
    return buf.getvalue()
