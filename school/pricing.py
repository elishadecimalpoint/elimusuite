"""ElimuSuite subscription pricing. Prices are per school per year and INCLUDE VAT.

* A single school: KES 25,000 a year.
* A school in a group of schools (2 or more schools): KES 18,000 a year per school; the group pays for every school in it.

Amounts and the VAT rate can be changed in the environment (PLATFORM_ANNUAL_PRICE, PLATFORM_GROUP_PRICE_PER_SCHOOL, PLATFORM_VAT_RATE)."""
import os
from decimal import Decimal, ROUND_HALF_UP

Q2 = Decimal('0.01')


def _d(name, default):
    try:
        return Decimal(str(os.environ.get(name, '') or default).replace(',', ''))
    except Exception:
        return Decimal(default)


def single_price():
    return _d('PLATFORM_ANNUAL_PRICE', '25000')


def group_price():
    return _d('PLATFORM_GROUP_PRICE_PER_SCHOOL', '18000')


def vat_rate():
    return _d('PLATFORM_VAT_RATE', '15')


def split(gross):
    """VAT-inclusive amount → (amount before VAT, VAT, total)."""
    gross = Decimal(gross).quantize(Q2)
    net = (gross * 100 / (100 + vat_rate())).quantize(Q2, rounding=ROUND_HALF_UP)
    return net, gross - net, gross


def school_group(school):
    """The group (of 2 or more schools) this school belongs to, if any."""
    try:
        from groups.models import SchoolGroup
    except Exception:
        return None
    for g in SchoolGroup.objects.filter(schools=school):
        if g.schools.count() >= 2:
            return g
    return None


def quote_school(school):
    g = school_group(school)
    gross = group_price() if g else single_price()
    net, vat, total = split(gross)
    return {'group': g, 'rate_label': f'Group rate (KES {group_price():,.0f} per school)' if g else 'Single school', 'net': net, 'vat': vat,
            'total': total, 'vat_rate': vat_rate(), 'per_year': gross}


def quote_group(group):
    n = group.schools.count()
    per = group_price() if n >= 2 else single_price()
    net, vat, total = split(per * n)
    return {'schools': n, 'per_school': per, 'net': net, 'vat': vat, 'total': total, 'vat_rate': vat_rate(),
            'saving': (single_price() - per) * n if n >= 2 else Decimal('0')}


def price_text():
    return (f'KES {single_price():,.0f} per school per year (VAT {vat_rate():g}% included). Groups of schools: KES {group_price():,.0f} '
            f'per school per year (VAT included).')


def invoice_pdf(*, to_name, to_lines, items, number, note=''):
    """Simple pro-forma invoice. items = [(description, qty, unit price incl. VAT)]."""
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from django.utils import timezone
    from django.utils.html import escape
    from .subscription import platform_payment_details
    pay = platform_payment_details()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=number)
    ss = getSampleStyleSheet()
    story = [Paragraph('<b>ElimuSuite</b> — school management system', ss['Title']),
             Paragraph(escape(os.environ.get('PLATFORM_LEGAL_DETAILS', 'ElimuSuite · WhatsApp / call +254 728 907 096')), ss['Normal']), Spacer(1, 10),
             Paragraph(f'<b>PRO-FORMA INVOICE</b> &nbsp; {escape(number)} &nbsp; · &nbsp; {timezone.localdate():%d %B %Y}', ss['Heading2']),
             Paragraph('<b>To:</b> ' + escape(to_name) + ''.join('<br/>' + escape(x) for x in to_lines if x), ss['Normal']), Spacer(1, 10)]
    rate = vat_rate()
    data = [['Description', 'Qty', 'Unit price (incl. VAT)', 'Amount (incl. VAT)']]
    gross = Decimal('0')
    for desc, qty, unit in items:
        data.append([Paragraph(escape(desc), ss['BodyText']), str(qty), f'{unit:,.2f}', f'{unit * qty:,.2f}'])
        gross += unit * qty
    net, vat, total = split(gross)
    data += [['', '', 'Amount before VAT', f'{net:,.2f}'], ['', '', f'VAT {rate:g}%', f'{vat:,.2f}'], ['', '', 'TOTAL (KES)', f'{total:,.2f}']]
    t = Table(data, colWidths=[86 * mm, 14 * mm, 38 * mm, 36 * mm])
    t.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 9), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 9), ('FONT', (2, -1), (-1, -1), 'Helvetica-Bold', 10),
                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f766e')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
                           ('GRID', (0, 0), (-1, -4), 0.3, colors.HexColor('#cbd5e1')), ('LINEABOVE', (2, -3), (-1, -3), 0.6, colors.black),
                           ('LINEABOVE', (2, -1), (-1, -1), 1, colors.black), ('ALIGN', (1, 0), (-1, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    story += [t, Spacer(1, 12)]
    how = []
    if pay['paybill']:
        how.append(f'M-Pesa Paybill <b>{escape(pay["paybill"])}</b>, account <b>{escape(number)}</b>')
    if pay['bank']:
        how.append('Bank: ' + escape(pay['bank']))
    story.append(Paragraph('<b>How to pay:</b> ' + ('; '.join(how) if how else 'contact ElimuSuite on WhatsApp / call +254 728 907 096.'), ss['Normal']))
    if note:
        story += [Spacer(1, 6), Paragraph(escape(note), ss['Normal'])]
    story += [Spacer(1, 6), Paragraph('This is a pro-forma invoice. The tax (eTIMS) invoice is issued when payment is received. Prices are per school per year and include VAT.',
                                      ss['Italic'])]
    doc.build(story)
    return buf.getvalue()
