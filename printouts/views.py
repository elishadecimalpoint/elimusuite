"""Bulk report forms (one learner, a stream or a whole class → one PDF) and class lists (PDF or Excel)."""
from datetime import date
from io import BytesIO

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import render, redirect

from school.access_control import permission_required, request_has_permission
from school.cbc import sort_key
from school.models import ClassLevel, Stream, Student, Term, Examination


def _levels():
    return sorted(ClassLevel.objects.all(), key=lambda c: sort_key(c.name))


def _scope(request):
    """Return (students queryset, label, class_level, stream) from scope/level/stream/student params."""
    src = request.POST if request.method == 'POST' else request.GET
    scope = src.get('scope', 'class')
    level = ClassLevel.objects.filter(pk=src.get('level') or 0).first()
    stream = Stream.objects.filter(pk=src.get('stream') or 0).select_related('class_level').first()
    qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').prefetch_related('guardians')
    if scope == 'student':
        s = Student.objects.filter(pk=src.get('student') or 0).select_related('class_level', 'stream').first()
        if not s:
            q = (src.get('q') or '').strip()
            s = Student.objects.filter(admission_number__iexact=q).select_related('class_level', 'stream').first() if q else None
        return (qs.filter(pk=s.pk) if s else qs.none()), (s.full_name if s else ''), (s.class_level if s else None), (s.stream if s else None)
    if scope == 'stream' and stream:
        return qs.filter(stream=stream), str(stream), stream.class_level, stream
    if level:
        return qs.filter(class_level=level), level.name, level, None
    return qs.none(), '', None, None


def _pdf(data, name):
    resp = HttpResponse(data, content_type='application/pdf')
    resp['Content-Disposition'] = f'inline; filename="{name}.pdf"'
    return resp


# ------------------------------------------------------------------ report forms
@permission_required('reportcards.view')
def report_forms(request):
    terms = Term.objects.select_related('academic_year').order_by('-start_date')
    exams = Examination.objects.select_related('class_level', 'term').order_by('-date', '-pk')[:200]
    ctx = {'levels': _levels(), 'streams': Stream.objects.select_related('class_level').order_by('class_level__name', 'name'),
           'terms': terms, 'exams': exams, 'current_term': terms.filter(is_current=True).first() or terms.first()}
    if request.method == 'POST':
        students, label, level, stream = _scope(request)
        students = list(students.order_by('stream__name', 'last_name', 'first_name'))
        if not students:
            messages.error(request, 'No learners found for that choice.')
            return render(request, 'printouts/report_forms.html', ctx)
        kind = request.POST.get('kind', 'term')
        if kind == 'exam':
            return _exam_forms(request, students, label, ctx)
        return _term_forms(request, students, label, ctx)
    return render(request, 'printouts/report_forms.html', ctx)


def _term_forms(request, students, label, ctx):
    from pypdf import PdfWriter, PdfReader
    from academics import services
    from academics.models import ReportCard
    from academics.views_reports import _verify_url
    term = Term.objects.filter(pk=request.POST.get('term') or 0).first()
    if not term:
        messages.error(request, 'Choose the term.')
        return render(request, 'printouts/report_forms.html', ctx)
    if request.POST.get('create_missing') and request_has_permission(request, 'reportcards.edit'):
        for s in students:
            ReportCard.objects.get_or_create(student=s, term=term, defaults={'class_level': s.class_level, 'stream': s.stream})
    cards = list(ReportCard.objects.filter(term=term, student__in=students).select_related('student', 'term__academic_year', 'class_level', 'stream')
                 .order_by('stream__name', 'student__last_name', 'student__first_name'))
    if request.POST.get('published_only'):
        cards = [c for c in cards if c.status == 'PUBLISHED']
    if not cards:
        messages.error(request, 'No report cards for that term yet. Tick "Create report cards that are missing", or create them under Report cards.')
        return render(request, 'printouts/report_forms.html', ctx)
    writer = PdfWriter()
    for c in cards:
        reader = PdfReader(BytesIO(services.render_pdf(c, request.current_school, _verify_url(request, c))))
        for page in reader.pages:
            writer.add_page(page)
    out = BytesIO()
    writer.write(out)
    return _pdf(out.getvalue(), f'report-forms-{label}-{term.name}'.replace(' ', '_').replace('/', '-'))


def _exam_forms(request, students, label, ctx):
    from analytics.engine import compute_exam
    from analytics.exports import slips_pdf
    exam = Examination.objects.filter(pk=request.POST.get('exam') or 0).first()
    if not exam:
        messages.error(request, 'Choose the exam.')
        return render(request, 'printouts/report_forms.html', ctx)
    a = compute_exam(exam)
    ids = {s.pk for s in students}
    rows = [r for r in a['rows'] if r['student'].pk in ids]
    if not rows:
        messages.error(request, f'None of these learners has marks in {exam.name} ({exam.class_level}).')
        return render(request, 'printouts/report_forms.html', ctx)
    return _pdf(slips_pdf(a, rows, request.current_school), f'exam-report-forms-{exam.name}-{label}'.replace(' ', '_').replace('/', '-'))


# ------------------------------------------------------------------ class lists
COLUMNS = [('adm', 'Admission no.'), ('name', 'Name'), ('gender', 'Gender'), ('stream', 'Class / stream'), ('dob', 'Date of birth'),
           ('age', 'Age'), ('guardian', 'Parent / guardian'), ('phone', 'Parent phone'), ('transport', 'Transport route'), ('admitted', 'Admitted')]
DEFAULT_COLS = ['adm', 'name', 'gender', 'stream']


def _value(s, key, transport):
    g = next(iter(s.guardians.all()), None)
    return {'adm': s.admission_number, 'name': s.full_name, 'gender': s.get_gender_display() if s.gender else '', 'stream': str(s.stream or s.class_level),
            'dob': s.date_of_birth.strftime('%d/%m/%Y') if s.date_of_birth else '', 'age': s.age or '', 'guardian': g.full_name if g else '',
            'phone': g.phone if g else '', 'transport': transport.get(s.pk, ''), 'admitted': s.admission_date.strftime('%d/%m/%Y') if s.admission_date else ''}[key]


@permission_required('classlists.export')
def class_lists(request):
    ctx = {'levels': _levels(), 'streams': Stream.objects.select_related('class_level').order_by('class_level__name', 'name'), 'columns': COLUMNS,
           'default_cols': DEFAULT_COLS}
    if request.GET.get('go'):
        students, label, level, stream = _scope(request)
        sort = request.GET.get('sort', 'name')
        order = {'adm': ['admission_number'], 'gender': ['gender', 'last_name', 'first_name'], 'name': ['last_name', 'first_name']}.get(sort, ['last_name', 'first_name'])
        split = request.GET.get('split') == '1' and stream is None
        students = list(students.order_by(*((['stream__name'] if split else []) + order)))
        if not students:
            messages.error(request, 'No learners found for that choice.')
            return render(request, 'printouts/class_lists.html', ctx)
        cols = [c for c in request.GET.getlist('cols') if c in dict(COLUMNS)] or DEFAULT_COLS
        try:
            blanks = max(0, min(int(request.GET.get('blanks') or 0), 15))
        except ValueError:
            blanks = 0
        blank_title = (request.GET.get('blank_title') or '').strip()[:40]
        transport = {}
        if 'transport' in cols:
            from school.models import StudentTransportAssignment
            for a in StudentTransportAssignment.objects.filter(status='ACTIVE', student__in=students).select_related('route'):
                transport[a.student_id] = a.route.name
        title = (request.GET.get('title') or '').strip()[:80] or f'Class list — {label}'
        groups = []
        if split:
            for s in students:
                key = str(s.stream or s.class_level)
                if not groups or groups[-1][0] != key:
                    groups.append((key, []))
                groups[-1][1].append(s)
        else:
            groups = [(label, students)]
        table = [(name, [[_value(s, c, transport) for c in cols] for s in rows]) for name, rows in groups]
        heads = [dict(COLUMNS)[c] for c in cols]
        if request.GET.get('format') == 'excel':
            return _class_list_xlsx(request.current_school, title, heads, table, blanks, blank_title)
        return _pdf(_class_list_pdf(request.current_school, title, heads, table, blanks, blank_title, request.GET.get('orient') == 'landscape'),
                    title.replace(' ', '_').replace('/', '-'))
    return render(request, 'printouts/class_lists.html', ctx)


def _class_list_pdf(school, title, heads, table, blanks, blank_title, landscape_page):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, PageBreak
    ss = getSampleStyleSheet()
    buf = BytesIO()
    size = landscape(A4) if landscape_page else A4
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm, title=title)

    def foot(canvas, d):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillGray(0.45)
        canvas.drawString(12 * mm, 7 * mm, f'{school.name} · printed {date.today():%d %b %Y}')
        canvas.drawRightString(size[0] - 12 * mm, 7 * mm, f'Page {d.page}')
        canvas.restoreState()

    story = []
    for gi, (name, rows) in enumerate(table):
        story += [Paragraph(school.name, ParagraphStyle('h', parent=ss['Title'], fontSize=14, spaceAfter=2)),
                  Paragraph(f'<b>{title if len(table) == 1 else title + " — " + name}</b> &nbsp; ({len(rows)} learners)', ss['Normal']), Spacer(1, 5)]
        head = ['#'] + heads + [blank_title or ''] * blanks
        data = [head] + [[i] + r + [''] * blanks for i, r in enumerate(rows, 1)]
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([('FONTSIZE', (0, 0), (-1, -1), 8.5), ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#98a2b3')),
                               ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eef2f6')), ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                               ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#fafbfc')]), ('TOPPADDING', (0, 0), (-1, -1), 3),
                               ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]))
        story.append(t)
        if gi < len(table) - 1:
            story.append(PageBreak())
    doc.build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


def _class_list_xlsx(school, title, heads, table, blanks, blank_title):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Border, Side
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style='thin', color='98A2B3')
    for name, rows in table:
        ws = wb.create_sheet((name or 'Class list')[:31].replace('/', '-'))
        ws.append([school.name])
        ws.append([title if len(table) == 1 else f'{title} — {name}'])
        ws['A1'].font, ws['A2'].font = Font(bold=True, size=13), Font(bold=True)
        ws.append(['#'] + heads + [blank_title or ''] * blanks)
        for c in ws[3]:
            c.font, c.fill = Font(bold=True), PatternFill('solid', fgColor='EEF2F6')
        for i, r in enumerate(rows, 1):
            ws.append([i] + r + [''] * blanks)
        for row in ws.iter_rows(min_row=3):
            for c in row:
                c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        for col in ws.iter_cols(min_row=3):
            ws.column_dimensions[col[0].column_letter].width = max(6, min(36, max(len(str(c.value or '')) for c in col) + 2))
        ws.freeze_panes = 'B4'
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{title.replace(" ", "_").replace("/", "-")}.xlsx"'
    return resp
