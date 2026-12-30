"""Learner ID cards: CR80 size (85.6 x 54 mm), ten to an A4 sheet. Front: school, photo, name, admission number, class, validity, QR code and Code128 barcode
of the admission number (the same codes the gate and library scan desks read). Back: return details and signature, laid out so a duplex print lines up."""
import datetime
from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

BRAND = (0.059, 0.463, 0.431)      # the esedu green
CW, CH = 85.6 * mm, 54 * mm
COLS, ROWS = 2, 5


def _fit(c, text, font, size, max_w, min_size=6):
    while size > min_size and c.stringWidth(text, font, size) > max_w:
        size -= 0.25
    return size


def _qr(c, text, x, y, size):
    w = qr.QrCodeWidget(text)
    b = w.getBounds()
    d = Drawing(size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0])
    d.add(w)
    renderPDF.draw(d, c, x, y)


def _image(c, field, x, y, w, h):
    if not field:
        return False
    try:
        with field.open('rb') as fh:
            c.drawImage(ImageReader(BytesIO(fh.read())), x, y, w, h, preserveAspectRatio=True, anchor='c', mask='auto')
        return True
    except Exception:
        return False


def _front(c, s, school, x, y, valid_until):
    c.setStrokeColorRGB(.75, .78, .85)
    c.roundRect(x, y, CW, CH, 3 * mm, stroke=1, fill=0)
    c.setFillColorRGB(*BRAND)
    c.roundRect(x, y + CH - 12 * mm, CW, 12 * mm, 3 * mm, stroke=0, fill=1)
    c.rect(x, y + CH - 12 * mm, CW, 5 * mm, stroke=0, fill=1)
    tx = x + 3 * mm
    if _image(c, getattr(school, 'logo', None), x + 2 * mm, y + CH - 11 * mm, 9 * mm, 9 * mm):
        tx = x + 12.5 * mm
    name = (school.name if school else 'School')
    c.setFillColorRGB(1, 1, 1)
    f = _fit(c, name, 'Helvetica-Bold', 9, CW - (tx - x) - 3 * mm)
    c.setFont('Helvetica-Bold', f)
    c.drawString(tx, y + CH - 6 * mm, name)
    c.setFont('Helvetica', 6.2)
    c.drawString(tx, y + CH - 9.8 * mm, 'LEARNER IDENTITY CARD')
    c.setFillColorRGB(0, 0, 0)
    px, py, pw, ph = x + 3 * mm, y + 15 * mm, 20 * mm, 24 * mm
    c.setStrokeColorRGB(.8, .83, .88)
    c.rect(px, py, pw, ph, stroke=1, fill=0)
    if not _image(c, s.photo, px, py, pw, ph):
        c.setFillColorRGB(.93, .95, .97)
        c.rect(px, py, pw, ph, stroke=0, fill=1)
        c.setFillColorRGB(.55, .6, .67)
        c.setFont('Helvetica-Bold', 14)
        initials = ''.join(w[0] for w in s.full_name.split()[:2]).upper()
        c.drawCentredString(px + pw / 2, py + ph / 2 - 4, initials)
        c.setFillColorRGB(0, 0, 0)
    text_x = x + 25.5 * mm
    avail = CW - (text_x - x) - 25 * mm
    full = s.full_name
    c.setFont('Helvetica-Bold', _fit(c, full, 'Helvetica-Bold', 9.5, avail))
    c.drawString(text_x, y + CH - 18 * mm, full)
    c.setFont('Helvetica', 7.5)
    c.drawString(text_x, y + CH - 22.5 * mm, f'Adm. No: {s.admission_number}')
    klass = f'{s.class_level.name if s.class_level else ""} {s.stream.name if s.stream else ""}'.strip()
    c.drawString(text_x, y + CH - 26.5 * mm, f'Class: {klass}'[:36])
    if valid_until:
        c.setFillColorRGB(.35, .4, .47)
        c.drawString(text_x, y + CH - 30.5 * mm, f'Valid until: {valid_until}')
        c.setFillColorRGB(0, 0, 0)
    _qr(c, s.admission_number, x + CW - 24 * mm, y + 14.5 * mm, 22 * mm)
    bc = code128.Code128(s.admission_number, barHeight=7 * mm, barWidth=0.3 * mm, humanReadable=False)
    bc.drawOn(c, x + 3 * mm, y + 5.5 * mm)
    c.setFont('Helvetica', 5.5)
    c.drawString(x + 3 * mm, y + 2.8 * mm, s.admission_number)


def _back(c, s, school, x, y):
    c.setStrokeColorRGB(.75, .78, .85)
    c.roundRect(x, y, CW, CH, 3 * mm, stroke=1, fill=0)
    c.setFillColorRGB(*BRAND)
    c.rect(x, y + CH - 4 * mm, CW, 4 * mm, stroke=0, fill=1)
    c.setFillColorRGB(0, 0, 0)
    c.setFont('Helvetica-Bold', 8)
    c.drawCentredString(x + CW / 2, y + CH - 9.5 * mm, (school.name if school else 'School')[:50])
    c.setFont('Helvetica', 6.6)
    lines = [l for l in [getattr(school, 'address', ''), ' · '.join(p for p in (getattr(school, 'phone', ''), getattr(school, 'email', '')) if p)] if l]
    ty = y + CH - 13.5 * mm
    for l in lines:
        c.drawCentredString(x + CW / 2, ty, l[:70])
        ty -= 3.4 * mm
    c.setFont('Helvetica-Oblique', 6.4)
    c.drawCentredString(x + CW / 2, ty - 1.5 * mm, 'This card is the property of the school and must be carried every day.')
    c.drawCentredString(x + CW / 2, ty - 5 * mm, 'If found, please return it to the school or call the number above.')
    bc = code128.Code128(s.admission_number, barHeight=6 * mm, barWidth=0.27 * mm, humanReadable=False)
    bc.drawOn(c, x + 4 * mm, y + 7 * mm)
    c.setStrokeColorRGB(.4, .45, .5)
    c.line(x + CW - 38 * mm, y + 9 * mm, x + CW - 4 * mm, y + 9 * mm)
    c.setFont('Helvetica', 5.8)
    c.drawCentredString(x + CW - 21 * mm, y + 6 * mm, 'Principal / Head teacher')
    c.drawString(x + 4 * mm, y + 3.5 * mm, f'{s.admission_number}  ·  Issued {datetime.date.today():%d %b %Y}')


def build_pdf(students, school, valid_until='', both_sides=True):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle('Learner ID cards')
    W, H = A4
    mx = (W - COLS * CW) / (COLS + 1)
    my = (H - ROWS * CH) / (ROWS + 1)
    per = COLS * ROWS
    students = list(students)
    if not students:
        c.setFont('Helvetica', 12)
        c.drawString(40, H - 60, 'No learners matched.')
    for start in range(0, len(students), per):
        chunk = students[start:start + per]
        for k, s in enumerate(chunk):
            col, row = k % COLS, k // COLS
            _front(c, s, school, mx + col * (CW + mx), H - (row + 1) * (CH + my), valid_until)
        c.showPage()
        if both_sides:
            for k, s in enumerate(chunk):
                col, row = k % COLS, k // COLS
                _back(c, s, school, mx + (COLS - 1 - col) * (CW + mx), H - (row + 1) * (CH + my))      # mirrored so a long-edge duplex print lines up
            c.showPage()
    c.save()
    return buf.getvalue()
