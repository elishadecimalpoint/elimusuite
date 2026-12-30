"""Leaving certificate PDF."""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def leaving_certificate(record, school):
    s = record.student
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=20 * mm, bottomMargin=20 * mm, title='Leaving certificate')
    ss = getSampleStyleSheet()
    centre = ParagraphStyle('c', parent=ss['Normal'], alignment=1, fontSize=11, leading=15)
    title = ParagraphStyle('t', parent=ss['Title'], fontSize=22, leading=26, textColor=colors.HexColor('#0f766e'))
    name = ParagraphStyle('n', parent=ss['Heading1'], alignment=1, fontSize=17, leading=22)
    body = ParagraphStyle('b', parent=ss['Normal'], fontSize=11.5, leading=19)
    addr = ' · '.join(x for x in (school.address, school.phone, school.email) if x)
    story = [Paragraph(school.name.upper(), ParagraphStyle('s', parent=title, fontSize=17, leading=21)), Paragraph(addr, centre),
             Paragraph(f'<i>{school.motto}</i>', centre) if school.motto else Spacer(1, 2), Spacer(1, 14 * mm),
             Paragraph('LEAVING CERTIFICATE', title), Paragraph(f'Certificate No. {record.certificate_number}', centre), Spacer(1, 10 * mm),
             Paragraph('This is to certify that', centre), Spacer(1, 3 * mm), Paragraph(s.full_name.upper() if hasattr(s, 'full_name') else str(s).upper(), name), Spacer(1, 6 * mm)]
    rows = [['Admission number', s.admission_number], ['Date of birth', f'{s.date_of_birth:%d %B %Y}' if s.date_of_birth else '—'],
            ['Date of admission', f'{s.admission_date:%d %B %Y}' if s.admission_date else '—'],
            ['Last class', f'{s.class_level.name if s.class_level else "—"}'], ['Date of leaving', f'{record.leaving_date:%d %B %Y}'],
            ['Reason for leaving', record.get_reason_display()], ['Going to', record.destination or '—'], ['Conduct', record.conduct or '—']]
    if record.remarks:
        rows.append(['Remarks', record.remarks])
    t = Table(rows, colWidths=[55 * mm, 105 * mm])
    t.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 11), ('TEXTCOLOR', (0, 0), (0, -1), colors.HexColor('#475569')),
                           ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#cbd5e1')), ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6)]))
    story += [t, Spacer(1, 8 * mm),
              Paragraph('The learner has cleared with the school (library, fees, school property and boarding) and leaves with the good wishes of the school.', body),
              Spacer(1, 22 * mm)]
    sig = Table([['______________________________', '______________________________'], ['Principal / Head teacher', 'School stamp'],
                 [f'Issued on {record.issued_on:%d %B %Y}' if record.issued_on else '', '']], colWidths=[80 * mm, 80 * mm])
    sig.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 10), ('ALIGN', (0, 0), (-1, -1), 'CENTER')]))
    story.append(sig)
    doc.build(story)
    return buf.getvalue()
