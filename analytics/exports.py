"""Excel and PDF exports for exam analysis."""
import io
from decimal import Decimal

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, A5, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether

INK = colors.HexColor('#1d2a2a')
MUTED = colors.HexColor('#6b7575')
RULE = colors.HexColor('#c9d1cf')
HEAD = colors.HexColor('#eef3f8')


def n(v, places=2):
    if v is None or v == '':
        return '–'
    try:
        return f'{Decimal(v):.{places}f}'
    except Exception:
        return str(v)


def dev(v):
    if v is None:
        return '–'
    v = Decimal(v)
    return f'+{v:.2f}' if v > 0 else f'{v:.2f}'


def _styles():
    ss = getSampleStyleSheet()
    b = ParagraphStyle('b', parent=ss['Normal'], fontName='Helvetica', fontSize=8.5, leading=11, textColor=INK)
    return {'b': b, 's': ParagraphStyle('s', parent=b, fontSize=7.5, textColor=MUTED),
            'h1': ParagraphStyle('h1', parent=b, fontName='Helvetica-Bold', fontSize=14, leading=18),
            'h2': ParagraphStyle('h2', parent=b, fontName='Helvetica-Bold', fontSize=10.5, leading=14, spaceBefore=8, spaceAfter=3)}


def _grid(rows, widths, font=7.5, head=True, bold_last=False, left_cols=1):
    t = Table(rows, colWidths=widths, repeatRows=1 if head else 0)
    st = [('FONT', (0, 0), (-1, -1), 'Helvetica', font), ('ALIGN', (left_cols, 0), (-1, -1), 'CENTER'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
          ('GRID', (0, 0), (-1, -1), 0.25, RULE), ('TOPPADDING', (0, 0), (-1, -1), 1.6), ('BOTTOMPADDING', (0, 0), (-1, -1), 1.6),
          ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2)]
    if head:
        st += [('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', font), ('BACKGROUND', (0, 0), (-1, 0), HEAD)]
    if bold_last:
        st += [('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', font)]
    t.setStyle(TableStyle(st))
    return t


def _title(a):
    e = a['exam']
    return f'{e.class_level.name} · {e.name} · {e.term.name} {e.academic_year.name}'


def _header_footer(school, a, landscape_mode=False):
    def draw(canvas, doc):
        canvas.saveState()
        w, h = doc.pagesize
        canvas.setFont('Helvetica-Bold', 9)
        canvas.setFillColor(INK)
        canvas.drawString(12 * mm, h - 9 * mm, school.name.upper())
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(w - 12 * mm, h - 9 * mm, _title(a))
        canvas.drawString(12 * mm, 7 * mm, 'ElimuSuite exam analysis')
        canvas.drawRightString(w - 12 * mm, 7 * mm, f'Page {doc.page}')
        canvas.restoreState()
    return draw


def _compact_name(r):
    s = r['student']
    return f'{s.first_name} {s.last_name}'[:26]


# ------------------------------------------------------------------ merit list
def merit_rows(a, rows, show_subjects=True):
    subs = a['subjects']
    head = ['Pos', 'Strm pos', 'Adm no.', 'Name', 'Stream'] + ([s.code or s.name[:4] for s in subs] if show_subjects else []) + \
           ['Entries', 'Total', 'Mean pts', 'Grade', 'Prev', 'Dev', 'Pos ±']
    out = [head]
    for r in rows:
        line = [r['position'] or '–', f"{r['stream_position']}/{r['stream_size']}" if r['stream_position'] else '–', r['student'].admission_number,
                _compact_name(r), r['stream'].name if r['stream'] else '']
        if show_subjects:
            for s in subs:
                e = r['marks'].get(s.pk)
                line.append(f"{e['score']:.0f} {e['grade']}" if e else r.get('special', {}).get(s.pk, ''))
        p = r['prev'] or {}
        line += [r['n'], n(r['total'], 0), n(r['mean_points'], 3), r['mean_grade'], n(p.get('mean_points'), 3) if p else '–', dev(p.get('deviation')) if p else '–',
                 (f"+{p['pos_change']}" if p.get('pos_change') and p['pos_change'] > 0 else str(p.get('pos_change') if p.get('pos_change') is not None else '–'))]
        out.append(line)
    return out


def merit_pdf(a, rows, school):
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=8 * mm, rightMargin=8 * mm, topMargin=13 * mm, bottomMargin=11 * mm)
    data = merit_rows(a, rows)
    nsub = len(a['subjects'])
    fixed = [9, 12, 20, 38, 14]
    tail = [10, 12, 13, 10, 13, 11, 10]
    avail = 281 - sum(fixed) - sum(tail)
    sw = max(9, avail / nsub) if nsub else 10
    widths = [w * mm for w in fixed] + [sw * mm] * nsub + [w * mm for w in tail]
    font = 7 if nsub <= 12 else 6
    o = a['overall']
    E = [Paragraph(f'Merit list — {_title(a)}', st['h1']),
         Paragraph(f"Entries {o['entries']} · Mean {n(o['mean_points'], 3)} ({o['mean_grade']})" + (f" · Deviation {dev(o['deviation'])} vs {a['compare'].name}" if a['compare'] else '') +
                   f" · Ranked by {a['settings'].get_ranking_basis_display().lower()}" + (f", {a['papers']['to_sit']} papers to be sat" if a['papers']['to_sit'] else ''), st['s']),
         Spacer(1, 3 * mm), _grid(data, widths, font=font, left_cols=4)]
    t = E[-1]
    t.setStyle(TableStyle([('ALIGN', (3, 1), (4, -1), 'LEFT')]))
    doc.build(E, onFirstPage=_header_footer(school, a), onLaterPages=_header_footer(school, a))
    return buf.getvalue()


def merit_xlsx(a, rows, school):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = 'Merit list'
    _merit_sheet(ws, a, rows, school)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _merit_sheet(ws, a, rows, school):
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    ws['A1'] = school.name
    ws['A1'].font = Font(bold=True, size=13)
    ws['A2'] = f'Merit list — {_title(a)}'
    ws['A2'].font = Font(bold=True)
    subs = a['subjects']
    head = ['Position', 'Stream position', 'Adm no.', 'Name', 'Stream', 'Gender']
    for s in subs:
        head += [s.code or s.name, 'Gr']
    head += ['Entries', 'Total marks', 'Total points', 'Mean points', 'Mean %', 'Mean grade', 'Prev mean', 'Deviation', 'Prev position', 'Position change']
    ws.append([])
    ws.append(head)
    hdr = ws.max_row
    for c in ws[hdr]:
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor='EEF3F8')
        c.alignment = Alignment(horizontal='center', wrap_text=True)
    for r in rows:
        p = r['prev'] or {}
        line = [r['position'], r['stream_position'], r['student'].admission_number, r['student'].full_name, r['stream'].name if r['stream'] else '', r['gender']]
        for s in subs:
            e = r['marks'].get(s.pk)
            sp = r.get('special', {}).get(s.pk)
            line += [float(e['score']) if e else sp, e['grade'] if e else sp]
        line += [r['n'], float(r['total']), float(r['total_points']), float(r['mean_points']) if r['mean_points'] is not None else None,
                 float(r['mean_pct']) if r['mean_pct'] is not None else None, r['mean_grade'],
                 float(p['mean_points']) if p.get('mean_points') is not None else None, float(p['deviation']) if p.get('deviation') is not None else None,
                 p.get('position'), p.get('pos_change')]
        ws.append(line)
    ws.freeze_panes = ws.cell(row=hdr + 1, column=5)
    widths = {1: 8, 2: 8, 3: 14, 4: 28, 5: 10, 6: 7}
    for i in range(1, len(head) + 1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(i, 7 if head[i - 1] == 'Gr' else 10)


# ------------------------------------------------------------------ full analysis workbook
def analysis_xlsx(a, school):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Summary'
    o = a['overall']
    ws.append([school.name]); ws['A1'].font = Font(bold=True, size=13)
    ws.append([f'Exam analysis — {_title(a)}']); ws['A2'].font = Font(bold=True)
    ws.append([])
    for k, v in [('Entries', o['entries']), ('Ranked', o['ranked']), ('Mean points', o['mean_points']), ('Mean grade', o['mean_grade']), ('Mean %', o['mean_pct']),
                 ('Compared with', a['compare'].name if a['compare'] else '—'), ('Previous mean', o['prev_mean_points']), ('Deviation', o['deviation']),
                 ('Target', o['target']), ('Against target', o['vs_target'])]:
        ws.append([k, float(v) if isinstance(v, Decimal) else v])
    ws.append([]); ws.append(['Grade', 'Count', '%'])
    for g in o['grade_dist']:
        ws.append([g['grade'], g['count'], g['pct']])
    ws.column_dimensions['A'].width = 22
    _merit_sheet(wb.create_sheet('Merit list'), a, a['rows'], school)
    ws = wb.create_sheet('Subjects')
    grades = a['grade_order']
    ws.append(['Rank', 'Subject', 'Entries', 'Mean score', 'Mean %', 'Mean points', 'Grade', 'Prev', 'Deviation', 'Target', 'vs target', 'Pass rate %', 'Std dev',
               'Highest', 'Lowest', 'Teachers'] + grades + [st.name for st in a['streams']] + ['Girls', 'Boys'])
    for s in sorted(a['subject_stats'], key=lambda x: x['rank']):
        gmap = dict(s['grades'])
        ws.append([s['rank'], s['subject'].name, s['entries'], _f(s['mean_score']), _f(s['mean_pct']), _f(s['mean_points']), s['mean_grade'], _f(s['prev_mean_points']),
                   _f(s['deviation']), _f(s['target']), _f(s['vs_target']), s['pass_rate'], s['std'], _f(s['highest']), _f(s['lowest']), ', '.join(s['teachers'])]
                  + [gmap.get(g, 0) for g in grades] + [_f(s['per_stream'].get(st.pk)) for st in a['streams']] + [_f(s['gender']['F']), _f(s['gender']['M'])])
    ws.column_dimensions['B'].width = 24
    ws = wb.create_sheet('Streams')
    ws.append(['Rank', 'Stream', 'Class teacher', 'Entries', 'Mean points', 'Grade', 'Mean %', 'Deviation', 'Top learner'] + grades)
    for s in a['stream_stats']:
        ws.append([s['rank'], s['name'], s['class_teacher'], s['entries'], _f(s['mean_points']), s['mean_grade'], _f(s['mean_pct']), _f(s['deviation']),
                   s['top']['student'].full_name if s['top'] else ''] + [c for _, c in s['grades']])
    ws = wb.create_sheet('Teachers')
    ws.append(['Rank', 'Teacher', 'Subject', 'Stream', 'Entries', 'Mean points', 'Grade', 'Deviation'])
    for t in a['teacher_stats']:
        ws.append([t['rank'], t['teacher'], t['subject'].name, t['stream'], t['entries'], _f(t['mean_points']), t['mean_grade'], _f(t['deviation'])])
    ws = wb.create_sheet('Improvement')
    ws.append(['Most improved', '', '', '', '', 'Most dropped'])
    ws.append(['Name', 'Stream', 'Prev', 'Now', 'Deviation', 'Name', 'Stream', 'Prev', 'Now', 'Deviation'])
    for i in range(max(len(a['improved']), len(a['dropped']))):
        line = []
        for lst in (a['improved'], a['dropped']):
            r = lst[i] if i < len(lst) else None
            line += [r['student'].full_name, r['stream'].name if r['stream'] else '', _f(r['prev']['mean_points']), _f(r['mean_points']), _f(r['prev']['deviation'])] if r else ['', '', '', '', '']
        ws.append(line)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _f(v):
    return float(v) if v is not None else None


# ------------------------------------------------------------------ board analysis report
def _bar(items, w=170 * mm, h=55 * mm, max_v=None, color='#2a6fdb', fmt='%.2f'):
    d = Drawing(w, h)
    if not items:
        return d
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 28, 22, w - 40, h - 34
    c.data = [[float(v or 0) for _, v in items]]
    c.categoryAxis.categoryNames = [str(l)[:10] for l, _ in items]
    c.categoryAxis.labels.fontSize = 6.5
    c.categoryAxis.labels.angle = 0 if len(items) <= 14 else 30
    c.valueAxis.valueMin = 0
    c.valueAxis.valueMax = float(max_v) if max_v else max(c.data[0] + [1]) * 1.15
    c.valueAxis.labels.fontSize = 6.5
    c.bars[0].fillColor = colors.HexColor(color)
    c.bars[0].strokeColor = None
    c.barLabelFormat = fmt
    c.barLabels.fontSize = 6
    c.barLabels.nudge = 6
    d.add(c)
    return d


def analysis_pdf(a, school):
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=15 * mm, bottomMargin=13 * mm)
    o = a['overall']
    E = [Paragraph(f'Examination analysis report', st['h1']), Paragraph(_title(a), st['b']), Spacer(1, 3 * mm)]
    kpi = [['Entries', 'Mean points', 'Mean grade', 'Mean %', 'Deviation', 'Target'],
           [o['entries'], n(o['mean_points'], 3), o['mean_grade'], n(o['mean_pct']), dev(o['deviation']), n(o['target']) if o['target'] is not None else '–']]
    t = _grid(kpi, [30 * mm] * 6, font=9)
    t.setStyle(TableStyle([('FONT', (0, 1), (-1, 1), 'Helvetica-Bold', 11)]))
    E += [t, Spacer(1, 1 * mm)]
    if a['compare']:
        E.append(Paragraph(f"Compared with {a['compare'].name} ({a['compare'].term.name} {a['compare'].academic_year.name}), mean {n(o['prev_mean_points'], 3)}. "
                           f"{a['movement']['improved']} learners improved, {a['movement']['dropped']} dropped, {a['movement']['same']} unchanged.", st['s']))
    if o['top']:
        E.append(Paragraph(f"Top learner: <b>{o['top']['student'].full_name}</b> ({o['top']['stream'].name if o['top']['stream'] else ''}) — mean {n(o['top']['mean_points'], 3)} {o['top']['mean_grade']}.", st['b']))
    E.append(Paragraph('Grade distribution (mean grades)', st['h2']))
    E.append(_grid([['Grade'] + [g['grade'] for g in o['grade_dist']], ['Learners'] + [g['count'] for g in o['grade_dist']], ['%'] + [g['pct'] for g in o['grade_dist']]],
                   [18 * mm] + [(164 / max(1, len(o['grade_dist']))) * mm] * len(o['grade_dist']), font=8))
    E.append(_bar([(g['grade'], g['count']) for g in o['grade_dist']], h=45 * mm, color='#10b981', fmt='%d'))
    E.append(Paragraph('Subject analysis', st['h2']))
    rows = [['Rank', 'Subject', 'Entries', 'Mean', 'Mean pts', 'Grade', 'Prev', 'Dev', 'Pass %', 'Teacher(s)']]
    for s in sorted(a['subject_stats'], key=lambda x: x['rank']):
        rows.append([s['rank'], s['subject'].name[:22], s['entries'], n(s['mean_score']), n(s['mean_points'], 3), s['mean_grade'], n(s['prev_mean_points'], 3), dev(s['deviation']),
                     s['pass_rate'] if s['pass_rate'] is not None else '–', Paragraph(', '.join(s['teachers'])[:50], st['s'])])
    g = _grid(rows, [10 * mm, 34 * mm, 13 * mm, 14 * mm, 16 * mm, 12 * mm, 15 * mm, 13 * mm, 13 * mm, 42 * mm], font=7.5)
    g.setStyle(TableStyle([('ALIGN', (1, 1), (1, -1), 'LEFT'), ('ALIGN', (9, 1), (9, -1), 'LEFT')]))
    E += [g, Spacer(1, 2 * mm), _bar([(s['subject'].name, s['mean_points']) for s in sorted(a['subject_stats'], key=lambda x: x['rank'])], max_v=o['max_points'])]
    E.append(PageBreak())
    E.append(Paragraph('Subject grade distribution', st['h2']))
    grades = a['grade_order']
    rows = [['Subject'] + grades + ['Mean']]
    for s in sorted(a['subject_stats'], key=lambda x: x['rank']):
        gm = dict(s['grades'])
        rows.append([s['subject'].name[:20]] + [gm.get(gr, 0) for gr in grades] + [s['mean_grade']])
    E.append(_grid(rows, [36 * mm] + [(134 / max(1, len(grades))) * mm] * len(grades) + [12 * mm], font=7))
    if a['streams']:
        E.append(Paragraph('Stream analysis', st['h2']))
        rows = [['Rank', 'Stream', 'Class teacher', 'Entries', 'Mean pts', 'Grade', 'Dev', 'Top learner']]
        for s in a['stream_stats']:
            rows.append([s['rank'], s['name'], s['class_teacher'][:22], s['entries'], n(s['mean_points'], 3), s['mean_grade'], dev(s['deviation']),
                         s['top']['student'].full_name[:26] if s['top'] else ''])
        E.append(_grid(rows, [11 * mm, 22 * mm, 38 * mm, 15 * mm, 17 * mm, 13 * mm, 15 * mm, 51 * mm], font=7.5))
        E.append(Paragraph('Subject means by stream', st['h2']))
        rows = [['Subject'] + [x.name for x in a['streams']] + ['All']]
        for s in sorted(a['subject_stats'], key=lambda x: x['rank']):
            rows.append([s['subject'].name[:22]] + [n(s['per_stream'].get(x.pk)) for x in a['streams']] + [n(s['mean_points'])])
        E.append(_grid(rows, [40 * mm] + [(130 / (len(a['streams']) + 1)) * mm] * (len(a['streams']) + 1), font=7.5))
    E.append(Paragraph('Teacher analysis (subject × stream)', st['h2']))
    rows = [['Rank', 'Teacher', 'Subject', 'Stream', 'Entries', 'Mean pts', 'Grade', 'Dev']]
    for t in a['teacher_stats'][:60]:
        rows.append([t['rank'], t['teacher'][:24], t['subject'].name[:18], t['stream'], t['entries'], n(t['mean_points'], 3), t['mean_grade'], dev(t['deviation'])])
    E.append(_grid(rows, [11 * mm, 44 * mm, 34 * mm, 20 * mm, 15 * mm, 17 * mm, 13 * mm, 15 * mm], font=7.5))
    gen = a['gender']
    if gen['F']['entries'] and gen['M']['entries']:
        E.append(Paragraph('Gender analysis', st['h2']))
        rows = [['', 'Entries', 'Mean pts', 'Grade']] + [[gen[k]['label'], gen[k]['entries'], n(gen[k]['mean_points'], 3), gen[k]['mean_grade']] for k in ('F', 'M')]
        E.append(_grid(rows, [30 * mm, 25 * mm, 25 * mm, 25 * mm], font=8))
    E.append(Paragraph('Top 10 learners', st['h2']))
    rows = [['Pos', 'Name', 'Stream', 'Mean pts', 'Grade', 'Dev']]
    for r in [r for r in a['rows'] if r['position']][:10]:
        rows.append([r['position'], r['student'].full_name[:30], r['stream'].name if r['stream'] else '', n(r['mean_points'], 3), r['mean_grade'],
                     dev(r['prev']['deviation']) if r['prev'] else '–'])
    E.append(_grid(rows, [12 * mm, 70 * mm, 25 * mm, 20 * mm, 16 * mm, 18 * mm], font=8))
    if a['improved'] or a['dropped']:
        E.append(Paragraph('Most improved and most dropped', st['h2']))
        rows = [['Most improved', 'Dev', 'Most dropped', 'Dev']]
        for i in range(max(len(a['improved']), len(a['dropped']))):
            ri = a['improved'][i] if i < len(a['improved']) else None
            rd = a['dropped'][i] if i < len(a['dropped']) else None
            rows.append([ri['student'].full_name[:30] if ri else '', dev(ri['prev']['deviation']) if ri else '', rd['student'].full_name[:30] if rd else '', dev(rd['prev']['deviation']) if rd else ''])
        E.append(_grid(rows, [62 * mm, 22 * mm, 62 * mm, 22 * mm], font=8))
    doc.build(E, onFirstPage=_header_footer(school, a), onLaterPages=_header_footer(school, a))
    return buf.getvalue()


# ------------------------------------------------------------------ result slips
def slips_pdf(a, rows, school, show_positions=True):
    st = _styles()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A5, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm)
    subjects = {s.pk: s for s in a['subjects']}
    teacher_of = {}
    for t in a['teacher_stats']:
        teacher_of[(t['subject'].pk, t['stream'])] = t['teacher']
    E = []
    for i, r in enumerate(rows):
        s = r['student']
        E.append(Paragraph(school.name.upper(), ParagraphStyle('sn', parent=st['h1'], fontSize=12, alignment=1)))
        if getattr(school, 'address', ''):
            E.append(Paragraph(school.address.replace('\n', ', '), ParagraphStyle('ad', parent=st['s'], alignment=1)))
        E.append(Paragraph(f'RESULT SLIP — {_title(a).upper()}', ParagraphStyle('t', parent=st['b'], fontName='Helvetica-Bold', alignment=1, spaceBefore=3, spaceAfter=4)))
        info = [['Name', s.full_name, 'Adm no.', s.admission_number], ['Class', f"{a['exam'].class_level.name} {r['stream'].name if r['stream'] else ''}", 'Gender', s.get_gender_display() if s.gender else '']]
        ti = Table(info, colWidths=[16 * mm, 56 * mm, 18 * mm, 38 * mm])
        ti.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 8), ('FONT', (0, 0), (0, -1), 'Helvetica-Bold', 8), ('FONT', (2, 0), (2, -1), 'Helvetica-Bold', 8),
                                ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5)]))
        E += [ti, Spacer(1, 2 * mm)]
        data = [['Subject', 'Score', '%', 'Grade', 'Points', 'Remark', 'Teacher']]
        bands = {b.grade: b.remark for b in a['grader'].bands()}
        for sid, e in sorted(r['marks'].items(), key=lambda kv: (subjects[kv[0]].code or 'zz', subjects[kv[0]].name)):
            data.append([subjects[sid].name[:20] + ('' if e['counted'] else ' *'), n(e['score'], 0), n(e['pct'], 0), e['grade'], n(e['points'], 0), bands.get(e['grade'], '')[:16],
                         (teacher_of.get((sid, r['stream'].name if r['stream'] else '—')) or '')[:16]])
        for sid, code in r.get('special', {}).items():
            data.append([subjects[sid].name[:20], code, '', code, '0', 'Absent' if code == 'X' else 'Irregularity', ''])
        data.append(['TOTAL / MEAN', n(r['total'], 0), n(r['mean_pct'], 1), r['mean_grade'], n(r['mean_points'], 3), '', ''])
        g = _grid(data, [34 * mm, 12 * mm, 10 * mm, 12 * mm, 13 * mm, 22 * mm, 25 * mm], font=7.5, bold_last=True)
        g.setStyle(TableStyle([('ALIGN', (0, 1), (0, -1), 'LEFT'), ('ALIGN', (5, 1), (6, -1), 'LEFT')]))
        E.append(g)
        if a['papers']['to_sit'] and any(not e['counted'] for e in r['marks'].values()):
            E.append(Paragraph(f"* Not counted in the mean (best {a['papers']['to_sit']} papers).", st['s']))
        summ = []
        if show_positions:
            summ.append(['Overall position', f"{r['position'] or '–'} out of {a['size']}" if a['settings'].show_class_size else str(r['position'] or '–'),
                         'Stream position', f"{r['stream_position'] or '–'} out of {r['stream_size'] or '–'}" if a['settings'].show_class_size else str(r['stream_position'] or '–')])
        if r['prev']:
            summ.append(['Previous mean', f"{n(r['prev']['mean_points'], 3)} ({r['prev']['mean_grade']})", 'Deviation', dev(r['prev']['deviation'])])
        summ.append(['Class mean', f"{n(a['overall']['mean_points'], 3)} ({a['overall']['mean_grade']})", 'Subjects', str(r['n'])])
        ts = Table(summ, colWidths=[28 * mm, 36 * mm, 26 * mm, 38 * mm])
        ts.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 8), ('FONT', (0, 0), (0, -1), 'Helvetica-Bold', 8), ('FONT', (2, 0), (2, -1), 'Helvetica-Bold', 8),
                                ('TOPPADDING', (0, 0), (-1, -1), 2)]))
        E += [Spacer(1, 2 * mm), ts, Spacer(1, 6 * mm)]
        sig = Table([['Class teacher: ____________________', 'Principal: ____________________']], colWidths=[64 * mm, 64 * mm])
        sig.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 8)]))
        E.append(sig)
        if i < len(rows) - 1:
            E.append(PageBreak())
    if not E:
        E.append(Paragraph('No learners.', st['b']))
    doc.build(E)
    return buf.getvalue()
