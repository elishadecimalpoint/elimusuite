"""ElimuSuite subscription pricing. Prices are per school and INCLUDE VAT.

* Termly: KES 5,000 per term.
* Yearly: KES 12,000 per year (KES 3,000 less than paying for three terms).

Amounts and the VAT rate can be changed in the environment (PLATFORM_TERM_PRICE, PLATFORM_ANNUAL_PRICE, PLATFORM_VAT_RATE)."""
import os
from decimal import Decimal, ROUND_HALF_UP

Q2 = Decimal('0.01')
TERMS_PER_YEAR = 3


def _d(name, default):
    try:
        return Decimal(str(os.environ.get(name, '') or default).replace(',', ''))
    except Exception:
        return Decimal(default)


def term_price():
    return _d('PLATFORM_TERM_PRICE', '5000')


def annual_price():
    return _d('PLATFORM_ANNUAL_PRICE', '12000')


def vat_rate():
    return _d('PLATFORM_VAT_RATE', '16')


def split(gross):
    """VAT-inclusive amount → (amount before VAT, VAT, total)."""
    gross = Decimal(gross).quantize(Q2)
    net = (gross * 100 / (100 + vat_rate())).quantize(Q2, rounding=ROUND_HALF_UP)
    return net, gross - net, gross


PLANS = {'TERM': 'Termly subscription (per term)', 'YEAR': 'Annual subscription (per year)'}


def quote_school(school=None, plan='YEAR'):
    """Price of one plan for a school. plan is 'TERM' or 'YEAR'. The price is the same for every school."""
    plan = 'TERM' if str(plan).upper().startswith('T') else 'YEAR'
    gross = term_price() if plan == 'TERM' else annual_price()
    net, vat, total = split(gross)
    return {'plan': plan, 'plan_label': PLANS[plan], 'net': net, 'vat': vat, 'total': total, 'vat_rate': vat_rate(), 'gross': gross}


def quotes_for(school=None):
    """Both plans, with how much paying yearly saves compared with three terms."""
    t, y = quote_school(school, 'TERM'), quote_school(school, 'YEAR')
    y['saving'] = max(term_price() * TERMS_PER_YEAR - annual_price(), Decimal('0'))
    return {'term': t, 'year': y}


def price_text():
    return f'KES {term_price():,.0f} per term or KES {annual_price():,.0f} per year, per school (VAT {vat_rate():g}% included).'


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
    story += [Spacer(1, 6), Paragraph('This is a pro-forma invoice. The tax (eTIMS) invoice is issued when payment is received. Prices are per school and include VAT.',
                                      ss['Italic'])]
    doc.build(story)
    return buf.getvalue()
