import csv
import io
from datetime import date
from decimal import Decimal

from django.http import HttpResponse, Http404
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_date

from school.access_control import request_has_permission
from school.models import ClassLevel, Stream, Term, Examination, LedgerAccount, Payment, Student, AuditEvent
from .registry import REPORTS, CATEGORIES

REQUIRED = {'term', 'exam', 'account', 'budget'}


def _choices():
    from fintech.models import Budget
    return {
        'class_level': ('Class', ClassLevel.objects.order_by('name')),
        'stream': ('Stream', Stream.objects.select_related('class_level').order_by('class_level__name', 'name')),
        'term': ('Term', Term.objects.select_related('academic_year').order_by('-start_date')),
        'exam': ('Assessment', Examination.objects.select_related('class_level', 'term').order_by('-date', '-pk')),
        'account': ('Ledger account', LedgerAccount.objects.order_by('code')),
        'budget': ('Budget', Budget.objects.order_by('-start_date')),
        'club': ('Club / society', _lazy('welfare.models', 'Club', 'name')),
        'hostel': ('Hostel', _lazy('boarding.models', 'Hostel', 'name')),
        'borrower': ('Learner', Student.objects.filter(library_loans__isnull=False).distinct().order_by('last_name', 'first_name')),
    }


def _lazy(module, model, order):
    import importlib
    return getattr(importlib.import_module(module), model).objects.order_by(order)


def _params(request, rep):
    """Parse filters with sensible defaults. Returns (params, missing_required, form_rows)."""
    today = timezone.localdate()
    g = request.GET
    params, missing, form = {}, [], []
    choices = _choices()
    current_term = Term.objects.filter(start_date__lte=today, end_date__gte=today).first() or Term.objects.order_by('-start_date').first()
    for f in rep.filters:
        if f in choices:
            label, qs = choices[f]
            obj = qs.filter(pk=g.get(f)).first() if (g.get(f) or '').isdigit() else None
            if obj is None and f == 'term':
                obj = current_term
            if obj is None and f == 'class_level' and rep.key == 'term_ranking':
                obj = None
            params[f] = obj
            if obj is None and (f in REQUIRED or (f == 'class_level' and rep.key == 'term_ranking')):
                missing.append(label)
            form.append({'name': f, 'label': label, 'type': 'select', 'options': qs, 'value': obj.pk if obj else '',
                         'optional': f not in REQUIRED and not (f == 'class_level' and rep.key == 'term_ranking')})
        elif f in ('date_from', 'date_to', 'on_date', 'as_at'):
            default = {'date_from': date(today.year, 1, 1), 'date_to': today, 'on_date': today, 'as_at': today}[f]
            value = parse_date(g.get(f) or '') or default
            params[f] = value
            form.append({'name': f, 'label': {'date_from': 'From', 'date_to': 'To', 'on_date': 'Date', 'as_at': 'As at'}[f], 'type': 'date', 'value': value.isoformat()})
        elif f == 'year':
            value = int(g.get('year')) if (g.get('year') or '').isdigit() else today.year
            params[f] = value
            form.append({'name': f, 'label': 'Year', 'type': 'number', 'value': value})
        elif f == 'threshold':
            params[f] = g.get('threshold') or '90'
            form.append({'name': f, 'label': 'Below % attendance', 'type': 'number', 'value': params[f]})
        elif f == 'min_balance':
            params[f] = g.get('min_balance') or '1'
            form.append({'name': f, 'label': 'Minimum balance (KES)', 'type': 'number', 'value': params[f]})
        elif f == 'status':
            params[f] = g.get('status') or 'ACTIVE'
            form.append({'name': f, 'label': 'Status', 'type': 'choice', 'options': Student.STATUS, 'value': params[f]})
        elif f == 'method':
            params[f] = g.get('method') or ''
            form.append({'name': f, 'label': 'Method', 'type': 'choice', 'options': [('', 'All')] + Payment.METHOD, 'value': params[f]})
    return params, missing, form


def reports_home(request):
    if not request.user.is_authenticated:
        from django.shortcuts import redirect
        return redirect('login')
    groups = []
    for cat in CATEGORIES:
        items = [r for r in REPORTS.values() if r.category == cat and request_has_permission(request, r.permission)]
        if items:
            groups.append((cat, items))
    if not groups:
        from school.access_control import permission_required
        return permission_required('reports.view')(lambda r: None)(request)
    return render(request, 'reports/home.html', {'groups': groups, 'total': sum(len(i) for _c, i in groups)})


def report_view(request, key):
    rep = REPORTS.get(key)
    if not rep:
        raise Http404
    if not request.user.is_authenticated:
        from django.shortcuts import redirect
        return redirect('login')
    if not request_has_permission(request, rep.permission):
        from school.access_control import permission_required
        return permission_required(rep.permission)(lambda r: None)(request)
    params, missing, form = _params(request, rep)
    data = None if missing else rep.func(params)
    fmt = request.GET.get('format')
    if data and fmt in ('csv', 'xlsx', 'pdf'):
        AuditEvent.objects.create(user=request.user, action=f'Exported report ({fmt})', model_name='Report', object_reference=key,
                                  ip_address=request.META.get('REMOTE_ADDR'))
        return {'csv': _csv, 'xlsx': _xlsx, 'pdf': _pdf}[fmt](request, rep, data, params)
    return render(request, 'reports/report.html', {'rep': rep, 'data': data, 'missing': missing, 'form': form,
                                                    'query': request.GET.urlencode()})


def _cell(v):
    if isinstance(v, Decimal):
        return float(v)
    if v is None:
        return ''
    return v


def _fmt(v):
    if isinstance(v, Decimal):
        return f'{v:,.2f}'
    if isinstance(v, float):
        return f'{v:,.1f}'
    if isinstance(v, date):
        return v.strftime('%d %b %Y')
    return '' if v is None else str(v)


def _filename(rep, ext):
    return f'{rep.key}-{timezone.localdate():%Y%m%d}.{ext}'


def _csv(request, rep, data, params):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{_filename(rep, "csv")}"'
    resp.write('﻿')  # Excel opens UTF-8 correctly
    w = csv.writer(resp)
    w.writerow([rep.title + (f' — {data["subtitle"]}' if data.get('subtitle') else '')])
    w.writerow(data['columns'])
    for r in data['rows']:
        w.writerow([_cell(c) for c in r])
    if data.get('totals'):
        w.writerow([_cell(c) for c in data['totals']])
    return resp


def _xlsx(request, rep, data, params):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    import re
    ws.title = re.sub(r'[\\/*?:\[\]]', '-', rep.title)[:31]
    school = request.current_school.name if request.current_school else ''
    ws.append([school]); ws['A1'].font = Font(bold=True, size=13)
    ws.append([rep.title + (f' — {data["subtitle"]}' if data.get('subtitle') else '')]); ws['A2'].font = Font(bold=True)
    ws.append([f'Generated {timezone.localtime():%d %b %Y %H:%M}'])
    ws.append([])
    ws.append(data['columns'])
    for c in ws[5]:
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor='E8F7F0')
    for r in data['rows']:
        ws.append([_cell(c) for c in r])
    if data.get('totals'):
        ws.append([_cell(c) for c in data['totals']])
        for c in ws[ws.max_row]:
            c.font = Font(bold=True)
    for i, col in enumerate(data['columns'], 1):
        width = max([len(str(col))] + [len(_fmt(r[i - 1])) for r in data['rows'][:200] if i - 1 < len(r)]) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(max(width, 8), 45)
        for row in ws.iter_rows(min_row=6, min_col=i, max_col=i):
            for cell in row:
                if isinstance(cell.value, float):
                    cell.number_format = '#,##0.00'
    ws.freeze_panes = 'A6'
    if data.get('notes'):
        ws.append([]); ws.append([data['notes']])
    resp = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{_filename(rep, "xlsx")}"'
    wb.save(resp)
    return resp


def _pdf(request, rep, data, params):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    buf = io.BytesIO()
    page = landscape(A4) if rep.landscape or len(data['columns']) > 8 else A4
    school = request.current_school.name if request.current_school else 'ElimuSuite'

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(12 * mm, 8 * mm, f'{school} · {rep.title} · generated {timezone.localtime():%d %b %Y %H:%M}')
        canvas.drawRightString(page[0] - 12 * mm, 8 * mm, f'Page {doc.page}')
        canvas.restoreState()
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=14 * mm, title=rep.title)
    small = ParagraphStyle('s', fontName='Helvetica', fontSize=7.2, leading=8.6)
    story = [Paragraph(f'<b>{school}</b>', ParagraphStyle('h', fontName='Helvetica-Bold', fontSize=13, leading=16)),
             Paragraph(rep.title + (f' — {data["subtitle"]}' if data.get('subtitle') else ''), ParagraphStyle('t', fontName='Helvetica', fontSize=10, leading=13)),
             Spacer(1, 4 * mm)]
    body = [[Paragraph(f'<b>{c}</b>', small) for c in data['columns']]]
    for r in data['rows']:
        body.append([Paragraph(_fmt(c), small) for c in r])
    if data.get('totals'):
        body.append([Paragraph(f'<b>{_fmt(c)}</b>', small) for c in data['totals']])
    if len(body) == 1:
        body.append([Paragraph('No records for the selected filters.', small)] + [''] * (len(data['columns']) - 1))
    t = Table(body, repeatRows=1)
    style = [('LINEBELOW', (0, 0), (-1, 0), 0.8, colors.black), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
             ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f5f7f6')]),
             ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2)]
    if data.get('totals'):
        style.append(('LINEABOVE', (0, -1), (-1, -1), 0.8, colors.black))
    t.setStyle(TableStyle(style))
    story.append(t)
    if data.get('notes'):
        story += [Spacer(1, 3 * mm), Paragraph(data['notes'], small)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = f'attachment; filename="{_filename(rep, "pdf")}"'
    return resp
