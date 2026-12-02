"""Annual report pack as PDF (ReportLab) and Excel (openpyxl), following the PSASB template order."""
import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether

Z = Decimal('0.00')
INK = colors.HexColor('#1d2a2a')
MUTED = colors.HexColor('#6b7575')
RULE = colors.HexColor('#c9d1cf')


def m(v):
    if v is None or v == '':
        return ''
    v = Decimal(v)
    s = f'{abs(v):,.2f}'
    return f'({s})' if v < 0 else s


def _styles():
    ss = getSampleStyleSheet()
    base = ParagraphStyle('b', parent=ss['Normal'], fontName='Helvetica', fontSize=9, leading=12, textColor=INK)
    return {
        'b': base, 'small': ParagraphStyle('s', parent=base, fontSize=8, textColor=MUTED),
        'h1': ParagraphStyle('h1', parent=base, fontName='Helvetica-Bold', fontSize=14, leading=18, spaceAfter=2),
        'h2': ParagraphStyle('h2', parent=base, fontName='Helvetica-Bold', fontSize=11, leading=14, spaceBefore=10, spaceAfter=4),
        'sub': ParagraphStyle('sub', parent=base, textColor=MUTED, spaceAfter=8),
        'cover': ParagraphStyle('c', parent=base, fontName='Helvetica-Bold', fontSize=20, leading=26, alignment=TA_CENTER),
        'coversub': ParagraphStyle('cs', parent=base, fontSize=12, leading=16, alignment=TA_CENTER, textColor=MUTED),
    }


_LINE = ParagraphStyle('ln', fontName='Helvetica', fontSize=9, leading=11, textColor=INK)
_LINE_INDENT = ParagraphStyle('lni', parent=_LINE, leftIndent=10)


class _Statement:
    """Builds a 4-column statement table: description | note | current | prior."""

    def __init__(self, label, plabel, note_col=True):
        self.rows = [['', 'Note' if note_col else '', label, plabel]]
        self.styles = [('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8), ('TEXTCOLOR', (0, 0), (-1, 0), MUTED),
                       ('LINEBELOW', (0, 0), (-1, 0), 0.5, RULE)]

    def sec(self, text):
        self.rows.append([text, '', '', ''])
        self.styles.append(('FONT', (0, len(self.rows) - 1), (0, len(self.rows) - 1), 'Helvetica-Bold', 9))

    def line(self, text, cur, pri, note='', indent=0, detail=False):
        self.rows.append([Paragraph(text, _LINE_INDENT if indent else _LINE), note, m(cur), m(pri)])
        if detail:
            self.styles.append(('TEXTCOLOR', (0, len(self.rows) - 1), (-1, len(self.rows) - 1), MUTED))
            self.styles.append(('FONTSIZE', (0, len(self.rows) - 1), (-1, len(self.rows) - 1), 8))

    def total(self, text, cur, pri, grand=False):
        self.rows.append([text, '', m(cur), m(pri)])
        i = len(self.rows) - 1
        self.styles += [('FONT', (0, i), (-1, i), 'Helvetica-Bold', 9), ('LINEABOVE', (2, i), (3, i), 0.6, INK)]
        if grand:
            self.styles.append(('LINEBELOW', (2, i), (3, i), 1.2, INK))

    def table(self):
        t = Table(self.rows, colWidths=[95 * mm, 12 * mm, 33 * mm, 33 * mm], repeatRows=1)
        t.setStyle(TableStyle([('FONT', (0, 1), (-1, -1), 'Helvetica', 9), ('ALIGN', (1, 0), (-1, -1), 'RIGHT'),
                               ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5), ('TOPPADDING', (0, 0), (-1, -1), 2.5)]
                              + self.styles))
        return t


def _grid(rows, widths, header=True, right_from=1):
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    st = [('FONT', (0, 0), (-1, -1), 'Helvetica', 8), ('ALIGN', (right_from, 0), (-1, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
          ('LINEBELOW', (0, 0), (-1, 0), 0.5, RULE), ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('TOPPADDING', (0, 0), (-1, -1), 2)]
    if header:
        st += [('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8), ('TEXTCOLOR', (0, 0), (-1, 0), MUTED)]
    t.setStyle(TableStyle(st))
    return t


NOTE_NUMBERS = {}


def _notes_index(pack):
    """Assign note numbers: 1 policies, then one per statement line, then special notes."""
    n = 2
    idx = {}
    for g in pack['perf']['revenue'] + pack['perf']['expenses']:
        idx[g['code']] = n; n += 1
    for key in ('current_assets', 'noncurrent_assets', 'current_liabilities', 'noncurrent_liabilities', 'equity'):
        for g in pack['pos'][key]:
            if g['code'] not in idx:
                idx[g['code']] = n; n += 1
    idx['_ppe'] = idx.get('PPE', n); n = max(n, idx['_ppe'] + 1)
    for k in ('_recv', '_grants', '_cashrecon', '_budget'):
        idx[k] = n; n += 1
    return idx


def build_pdf(pack):
    st = _styles()
    buf = io.BytesIO()
    school, s = pack['school'], pack['settings']
    L, PL = pack['label'], pack['plabel']
    end, start = pack['end'], pack['start']

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, f'{school.name} · Annual report and financial statements for the year ended {end:%d %B %Y}')
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f'Page {doc.page}')
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f'{school.name} annual report {L}')
    E = []
    idx = _notes_index(pack)

    # --- Cover
    E += [Spacer(1, 60 * mm), Paragraph(school.name.upper(), st['cover']), Spacer(1, 6 * mm),
          Paragraph('ANNUAL REPORT AND FINANCIAL STATEMENTS', st['coversub']),
          Paragraph(f'FOR THE FINANCIAL YEAR ENDED {end:%d %B %Y}'.upper(), st['coversub']), Spacer(1, 10 * mm),
          Paragraph('Prepared in accordance with International Public Sector Accounting Standards (IPSAS), accrual basis, '
                    'in the format prescribed by the Public Sector Accounting Standards Board (PSASB).', st['coversub']), PageBreak()]

    # --- Contents
    contents = ['Key entity information and management', 'Statement of management responsibilities', 'Statement of financial position',
                'Statement of financial performance', 'Statement of changes in net assets', 'Statement of cash flows',
                'Statement of comparison of budget and actual amounts', 'Notes to the financial statements', 'Annex: fixed asset register']
    E += [Paragraph('Contents', st['h1']), Spacer(1, 4 * mm)] + [Paragraph(f'{i}. {c}', st['b']) for i, c in enumerate(contents, 1)] + [PageBreak()]

    # --- Key entity information
    prof = school
    info = [['Entity', school.name], ['Entity type', s.entity_type]]
    for label, attr in (('County', 'county'), ('KNEC / institution code', 'knec_code'), ('Head teacher', 'head_teacher_name'), ('Postal address', 'address'), ('Telephone', 'phone'), ('Email', 'email')):
        val = getattr(prof, attr, '') if prof else ''
        if val:
            info.append([label, str(val)])
    info += [['Principal / Accounting Officer', s.principal_name or '—'], ['Chair, Board of Management', s.board_chair_name or '—'],
             ['Bursar / Accountant', s.bursar_name or '—'], ['Bankers', s.bankers or '—'], ['Independent auditors', s.auditors]]
    E += [Paragraph('1. Key entity information and management', st['h1']), Spacer(1, 3 * mm),
          _grid([[Paragraph(a, st['b']), Paragraph(b.replace('\n', '<br/>'), st['b'])] for a, b in info], [60 * mm, 114 * mm], header=False, right_from=9)]

    # --- Responsibilities
    E += [Spacer(1, 6 * mm), Paragraph('2. Statement of management responsibilities', st['h1'])]
    for para in s.management_responsibility.split('\n\n'):
        E.append(Paragraph(para.strip().replace('\n', ' '), st['b']))
        E.append(Spacer(1, 2 * mm))
    sig = [['', '', ''], ['Principal / Accounting Officer', 'Chair, Board of Management', 'Date'],
           [s.principal_name or '', s.board_chair_name or '', '']]
    t = Table(sig, colWidths=[60 * mm, 60 * mm, 50 * mm], rowHeights=[16 * mm, None, None])
    t.setStyle(TableStyle([('LINEABOVE', (0, 1), (-1, 1), 0.5, INK), ('FONT', (0, 1), (-1, -1), 'Helvetica', 8), ('TEXTCOLOR', (0, 1), (-1, 1), MUTED)]))
    E += [Spacer(1, 4 * mm), t, PageBreak()]

    # --- Financial position
    pos = pack['pos']
    S = _Statement(L, PL)
    E += [Paragraph('3. Statement of financial position', st['h1']), Paragraph(f'As at {end:%d %B %Y} · {school.currency}', st['sub'])]
    for key, title, tot in (('current_assets', 'Current assets', 'total_current_assets'), ('noncurrent_assets', 'Non-current assets', 'total_noncurrent_assets')):
        S.sec(title)
        for g in pos[key]:
            S.line(g['label'], g['cur'], g['pri'], idx.get(g['code'], ''), 1)
        S.total(f'Total {title.lower()}', pos[tot]['cur'], pos[tot]['pri'])
    S.total('Total assets', pos['total_assets']['cur'], pos['total_assets']['pri'], grand=True)
    for key, title, tot in (('current_liabilities', 'Current liabilities', 'total_current_liabilities'), ('noncurrent_liabilities', 'Non-current liabilities', 'total_noncurrent_liabilities')):
        S.sec(title)
        for g in pos[key]:
            S.line(g['label'], g['cur'], g['pri'], idx.get(g['code'], ''), 1)
        S.total(f'Total {title.lower()}', pos[tot]['cur'], pos[tot]['pri'])
    S.total('Total liabilities', pos['total_liabilities']['cur'], pos['total_liabilities']['pri'], grand=True)
    S.sec('Net assets')
    for g in pos['equity']:
        S.line(g['label'], g['cur'], g['pri'], idx.get(g['code'], ''), 1)
    S.line('Accumulated surplus from operations', pos['surplus_to_date']['cur'], pos['surplus_to_date']['pri'], '', 1)
    S.total('Total net assets', pos['net_assets']['cur'], pos['net_assets']['pri'], grand=True)
    E += [S.table(), Spacer(1, 6 * mm), Paragraph('The financial statements were approved by the Board of Management on ________________ and signed on its behalf by:', st['small']),
          Spacer(1, 12 * mm), t, PageBreak()]

    # --- Performance
    perf = pack['perf']
    S = _Statement(L, PL)
    E += [Paragraph('4. Statement of financial performance', st['h1']), Paragraph(f'For the year ended {end:%d %B %Y}', st['sub'])]
    S.sec('Revenue')
    for g in perf['revenue']:
        S.line(g['label'], g['cur'], g['pri'], idx.get(g['code'], ''), 1)
    S.total('Total revenue', perf['total_revenue']['cur'], perf['total_revenue']['pri'])
    S.sec('Expenses')
    for g in perf['expenses']:
        S.line(g['label'], g['cur'], g['pri'], idx.get(g['code'], ''), 1)
    S.total('Total expenses', perf['total_expenses']['cur'], perf['total_expenses']['pri'])
    S.total('Surplus / (deficit) for the year', perf['surplus']['cur'], perf['surplus']['pri'], grand=True)
    E += [S.table(), PageBreak()]

    # --- Changes in net assets
    ch = pack['changes']
    E += [Paragraph('5. Statement of changes in net assets', st['h1']), Paragraph(f'For the year ended {end:%d %B %Y}', st['sub'])]
    rows = [['', 'Contributed capital & reserves', 'Accumulated surplus', 'Total']]
    for yr, c, s0, e0 in (('pri', ch['pri'], pack['pstart'], pack['pend']), ('cur', ch['cur'], start, end)):
        rows.append([f'Balance as at {s0:%d %B %Y}', m(c['open_contrib']), m(c['open_acc']), m(c['opening'])])
        rows.append(['Surplus / (deficit) for the year', '', m(c['surplus']), m(c['surplus'])])
        rows.append(['Capital contributions and other movements', m(c['other_movements']), '', m(c['other_movements'])])
        rows.append([f'Balance as at {e0:%d %B %Y}', m(c['close_contrib']), m(c['close_acc']), m(c['closing'])])
    g = _grid(rows, [74 * mm, 36 * mm, 32 * mm, 32 * mm])
    g.setStyle(TableStyle([('FONT', (0, 4), (-1, 4), 'Helvetica-Bold', 8), ('FONT', (0, 8), (-1, 8), 'Helvetica-Bold', 8),
                           ('LINEABOVE', (1, 4), (-1, 4), 0.5, INK), ('LINEABOVE', (1, 8), (-1, 8), 0.5, INK), ('LINEBELOW', (1, 8), (-1, 8), 1.2, INK)]))
    E += [g, PageBreak()]

    # --- Cash flows
    cf = pack['cash']
    S = _Statement(L, PL)
    E += [Paragraph('6. Statement of cash flows', st['h1']), Paragraph(f'For the year ended {end:%d %B %Y} · direct method', st['sub'])]
    for sec, title in (('operating', 'Cash flows from operating activities'), ('investing', 'Cash flows from investing activities'), ('financing', 'Cash flows from financing activities')):
        S.sec(title)
        for r in cf['rows']:
            if r['section'] == sec:
                S.line(r['label'], r['cur'], r['pri'], idx['_cashrecon'] if sec == 'operating' and r is cf['rows'][0] else '', 1)
        S.total(f'Net cash flows from {sec} activities', cf[sec]['cur'], cf[sec]['pri'])
    S.total('Net increase / (decrease) in cash and cash equivalents', cf['net']['cur'], cf['net']['pri'])
    S.line('Cash and cash equivalents at 1 July / start of year', cf['opening']['cur'], cf['opening']['pri'])
    S.total('Cash and cash equivalents at end of year', cf['closing']['cur'], cf['closing']['pri'], grand=True)
    E += [S.table(), PageBreak()]

    # --- Budget comparison
    E += [Paragraph('7. Statement of comparison of budget and actual amounts', st['h1'])]
    bva = pack['bva']
    if bva:
        E.append(Paragraph(f'{pack["budget"].name} · {pack["budget"].start_date:%d %b %Y} – {pack["budget"].end_date:%d %b %Y} · accrual basis (same basis as the financial statements)', st['sub']))
        rows = [['', 'Original budget', 'Adjustments', 'Final budget', 'Actual', 'Variance', '% used']]
        for key, title in (('income', 'Revenue'), ('expense', 'Expenditure')):
            rows.append([title, '', '', '', '', '', ''])
            for r in bva[key]['rows']:
                rows.append([f"  {r['account'].code} {r['account'].name[:38]}", m(r['original']), m(r['final'] - r['original']), m(r['final']),
                             m(r['actual']), m(r['variance']), f"{r['pct']}%" if r['pct'] is not None else '—'])
            sec = bva[key]
            rows.append([f'Total {title.lower()}', m(sec['original']), m(sec['final'] - sec['original']), m(sec['final']), m(sec['actual']), m(sec['variance']), ''])
        rows.append(['Net surplus / (deficit)', '', '', m(bva['net_final']), m(bva['net_actual']), m(bva['net_final'] - bva['net_actual']), ''])
        E.append(_grid(rows, [56 * mm, 21 * mm, 20 * mm, 21 * mm, 21 * mm, 21 * mm, 14 * mm]))
        E.append(Spacer(1, 3 * mm))
        E.append(Paragraph('Variances above 10% should be explained by management in the notes, as required by IPSAS 24.', st['small']))
    else:
        E.append(Paragraph('No budget was recorded for this year. IPSAS 24 requires a comparison when the approved budget is made publicly available.', st['b']))
    E.append(PageBreak())

    # --- Notes
    E += [Paragraph('8. Notes to the financial statements', st['h1']), Paragraph('1. Statement of compliance and significant accounting policies', st['h2'])]
    for p in pack['policies']:
        E += [Paragraph(p.replace('\n', '<br/>'), st['b']), Spacer(1, 2 * mm)]
    groups = [(g, 'perf') for g in perf['revenue'] + perf['expenses']]
    seen = set(g['code'] for g, _ in groups)
    for key in ('current_assets', 'noncurrent_assets', 'current_liabilities', 'noncurrent_liabilities', 'equity'):
        for g in pos[key]:
            if g['code'] not in seen:
                groups.append((g, 'pos')); seen.add(g['code'])
    def ppe_note():
        E.append(Paragraph(f"{idx['_ppe']}. Property, plant and equipment (IPSAS 17)", st['h2']))
        if pack['ppe']:
            rows = [['Category', 'Cost b/f', 'Additions', 'Disposals', 'Cost c/f', 'Dep. b/f', 'Charge', 'On disposals', 'Dep. c/f', 'NBV']]
            for r in pack['ppe'] + [dict(category='Total', **pack['ppe_tot'])]:
                rows.append([r['category'][:20]] + [m(r[k]) for k in ('cost_bf', 'additions', 'disposals', 'cost_cf', 'dep_bf', 'charge', 'dep_disposals', 'dep_cf', 'nbv')])
            tg = _grid(rows, [28 * mm] + [16.2 * mm] * 9)
            tg.setStyle(TableStyle([('FONT', (0, 0), (-1, -1), 'Helvetica', 6.3), ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 6.3), ('LINEABOVE', (1, -1), (-1, -1), 0.5, INK),
                                    ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2)]))
            E.extend([tg, Spacer(1, 2 * mm), Paragraph('Depreciation is charged on a straight-line basis over the estimated useful life of each asset. Land is not depreciated.', st['small'])])
        else:
            E.append(Paragraph('No property, plant and equipment is recorded in the fixed asset register.', st['b']))

    ppe_done = False
    for g, _ in groups:
        if g['code'] == 'PPE':
            ppe_note(); ppe_done = True
            continue
        rows = [['', L, PL]] + [[Paragraph(a['label'], st['b']), m(a['cur']), m(a['pri'])] for a in g['accounts']] + [['Total', m(g['cur']), m(g['pri'])]]
        tg = _grid(rows, [110 * mm, 32 * mm, 32 * mm])
        tg.setStyle(TableStyle([('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 8), ('LINEABOVE', (1, -1), (-1, -1), 0.5, INK)]))
        E.append(KeepTogether([Paragraph(f"{idx.get(g['code'])}. {g['label']}", st['h2']), tg]))

    if not ppe_done:
        ppe_note()

    # Receivables ageing
    rv = pack['receivables']
    E.append(Paragraph(f"{idx['_recv']}. Receivables from exchange transactions — ageing and impairment", st['h2']))
    rows = [['Age of fee balance', 'Gross', 'Impairment rate', 'Allowance']] + [[b['label'], m(b['gross']), f"{b['rate']}%", m(b['allowance'])] for b in rv['buckets']]
    rows += [['Total', m(rv['gross']), '', m(rv['required'])], ['Allowance booked in the ledger', '', '', m(rv['booked'])], ['Net receivables', '', '', m(rv['net'])]]
    E.append(_grid(rows, [70 * mm, 35 * mm, 34 * mm, 35 * mm]))

    # Grants
    gr = pack['grants']
    E.append(Paragraph(f"{idx['_grants']}. Transfers from government and other grants (IPSAS 23)", st['h2']))
    if gr['rows']:
        rows = [['Date', 'Grantor', 'Type', 'Received', 'Revenue', 'Unspent']]
        rows += [[f"{r['g'].date:%d %b %Y}", Paragraph(r['g'].grantor, st['b']), Paragraph(r['g'].get_grantor_type_display(), st['small']), m(r['received']), m(r['recognised']), m(r['unspent'])] for r in gr['rows']]
        rows.append(['Total', '', '', m(gr['received']), m(gr['recognised']), m(gr['unspent'])])
        E.append(_grid(rows, [19 * mm, 52 * mm, 37 * mm, 22 * mm, 22 * mm, 22 * mm], right_from=3))
        E.append(Paragraph('Unconditional transfers are recognised as revenue when received. Transfers with unmet conditions are held as a liability until the conditions are satisfied.', st['small']))
    else:
        E.append(Paragraph('No grants were recorded in the grants register for this year.', st['b']))

    # Cash reconciliation
    cr = pack['cash_recon']
    E.append(Paragraph(f"{idx['_cashrecon']}. Reconciliation of surplus to net cash flows from operating activities", st['h2']))
    rows = [['', L]] + [[l['label'], m(l['amount'])] for l in cr['lines']] + [['Net cash flows from operating activities (computed)', m(cr['computed'])],
                                                                               ['Per statement of cash flows', m(cr['actual'])]]
    if cr['difference']:
        rows.append(['Difference to investigate (classification)', m(cr['difference'])])
    E.append(_grid(rows, [140 * mm, 34 * mm]))

    # Budget note
    E.append(Paragraph(f"{idx['_budget']}. Budget information", st['h2']))
    E.append(Paragraph('The budget is prepared on the same accrual basis and classification as the financial statements and covers the same period. '
                       'Original and final budget amounts are shown in the statement of comparison of budget and actual amounts.', st['b']))
    E.append(PageBreak())

    # --- Annex: asset register
    E += [Paragraph('Annex: fixed asset register', st['h1']), Paragraph(f'As at {end:%d %B %Y}', st['sub'])]
    rows = [['Tag', 'Description', 'Category', 'Acquired', 'Cost', 'Acc. dep.', 'NBV', 'Status']]
    for a in pack['assets']:
        rows.append([a.tag, Paragraph(a.description[:60], st['small']), Paragraph(a.get_category_display(), st['small']), f'{a.acquisition_date:%d/%m/%Y}',
                     m(a.cost), m(a.accumulated_depreciation), m(a.net_book_value), a.get_status_display()])
    if len(rows) == 1:
        rows.append(['—', 'No assets recorded', '', '', '', '', '', ''])
    ar = _grid(rows, [15 * mm, 40 * mm, 24 * mm, 15 * mm, 21 * mm, 20 * mm, 21 * mm, 18 * mm], right_from=4)
    ar.setStyle(TableStyle([('FONT', (0, 1), (-1, -1), 'Helvetica', 7), ('ALIGN', (7, 0), (7, -1), 'LEFT'), ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 3)]))
    E.append(ar)

    doc.build(E, onFirstPage=lambda c, d: None, onLaterPages=footer)
    return buf.getvalue()


def build_xlsx(pack):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, Border, Side
    wb = Workbook()
    bold, muted = Font(bold=True), Font(color='6B7575', size=9)
    num = '#,##0.00;(#,##0.00);"-"'
    top = Border(top=Side(style='thin'))
    L, PL = pack['label'], pack['plabel']

    def sheet(title, heading, sub, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title[:31]
        ws['A1'] = pack['school'].name; ws['A1'].font = Font(bold=True, size=13)
        ws['A2'] = heading; ws['A2'].font = bold
        ws['A3'] = sub; ws['A3'].font = muted
        ws.column_dimensions['A'].width = 58
        for c in 'BCDEFGHIJK':
            ws.column_dimensions[c].width = 16
        ws.append([])
        return ws

    def two_col(ws):
        ws.append(['', L, PL])
        for c in ws[ws.max_row]:
            c.font = muted

    def put(ws, label, cur=None, pri=None, style=None):
        ws.append([label, cur, pri])
        r = ws[ws.max_row]
        for c in r[1:]:
            c.number_format = num
        if style in ('sec', 'tot'):
            r[0].font = bold
        if style == 'tot':
            for c in r:
                c.font = bold
            r[1].border = r[2].border = top
        if style == 'detail':
            for c in r:
                c.font = muted

    pos, perf, cf = pack['pos'], pack['perf'], pack['cash']
    ws = sheet('Financial position', 'Statement of financial position', f"As at {pack['end']:%d %B %Y}", first=True); two_col(ws)
    for key, title, tot in (('current_assets', 'Current assets', 'total_current_assets'), ('noncurrent_assets', 'Non-current assets', 'total_noncurrent_assets'),
                            ('current_liabilities', 'Current liabilities', 'total_current_liabilities'), ('noncurrent_liabilities', 'Non-current liabilities', 'total_noncurrent_liabilities')):
        put(ws, title, style='sec')
        for g in pos[key]:
            put(ws, '   ' + g['label'], g['cur'], g['pri'])
        put(ws, f'Total {title.lower()}', pos[tot]['cur'], pos[tot]['pri'], 'tot')
        if key == 'noncurrent_assets':
            put(ws, 'TOTAL ASSETS', pos['total_assets']['cur'], pos['total_assets']['pri'], 'tot')
    put(ws, 'TOTAL LIABILITIES', pos['total_liabilities']['cur'], pos['total_liabilities']['pri'], 'tot')
    put(ws, 'Net assets', style='sec')
    for g in pos['equity']:
        put(ws, '   ' + g['label'], g['cur'], g['pri'])
    put(ws, '   Accumulated surplus from operations', pos['surplus_to_date']['cur'], pos['surplus_to_date']['pri'])
    put(ws, 'TOTAL NET ASSETS', pos['net_assets']['cur'], pos['net_assets']['pri'], 'tot')

    ws = sheet('Financial performance', 'Statement of financial performance', f"For the year ended {pack['end']:%d %B %Y}"); two_col(ws)
    for key, title, tot in (('revenue', 'Revenue', 'total_revenue'), ('expenses', 'Expenses', 'total_expenses')):
        put(ws, title, style='sec')
        for g in perf[key]:
            put(ws, '   ' + g['label'], g['cur'], g['pri'])
            for a in g['accounts']:
                put(ws, '        ' + a['label'], a['cur'], a['pri'], 'detail')
        put(ws, f'Total {title.lower()}', perf[tot]['cur'], perf[tot]['pri'], 'tot')
    put(ws, 'SURPLUS / (DEFICIT) FOR THE YEAR', perf['surplus']['cur'], perf['surplus']['pri'], 'tot')

    ws = sheet('Changes in net assets', 'Statement of changes in net assets', f"For the year ended {pack['end']:%d %B %Y}"); two_col(ws)
    ch = pack['changes']
    for label, k in (('Opening net assets', 'opening'), ('Surplus / (deficit) for the year', 'surplus'), ('Capital contributions and other movements', 'other_movements')):
        put(ws, label, ch['cur'][k], ch['pri'][k])
    put(ws, 'Closing net assets', ch['cur']['closing'], ch['pri']['closing'], 'tot')

    ws = sheet('Cash flows', 'Statement of cash flows (direct method)', f"For the year ended {pack['end']:%d %B %Y}"); two_col(ws)
    for sec in ('operating', 'investing', 'financing'):
        put(ws, f'Cash flows from {sec} activities', style='sec')
        for r in cf['rows']:
            if r['section'] == sec:
                put(ws, '   ' + r['label'], r['cur'], r['pri'])
        put(ws, f'Net cash from {sec} activities', cf[sec]['cur'], cf[sec]['pri'], 'tot')
    put(ws, 'Net increase / (decrease) in cash', cf['net']['cur'], cf['net']['pri'])
    put(ws, 'Cash at start of year', cf['opening']['cur'], cf['opening']['pri'])
    put(ws, 'Cash at end of year', cf['closing']['cur'], cf['closing']['pri'], 'tot')
    ws.append([]); put(ws, 'Reconciliation of surplus to operating cash flows', style='sec')
    for l in pack['cash_recon']['lines']:
        put(ws, '   ' + l['label'], l['amount'])
    put(ws, 'Net cash from operating activities', pack['cash_recon']['computed'], style='tot')

    if pack['bva']:
        bva = pack['bva']
        ws = sheet('Budget vs actual', 'Statement of comparison of budget and actual amounts', pack['budget'].name)
        ws.append(['', 'Original', 'Final', 'Actual', 'Variance', '% used'])
        for key in ('income', 'expense'):
            ws.append(['Revenue' if key == 'income' else 'Expenditure']); ws[ws.max_row][0].font = bold
            for r in bva[key]['rows']:
                ws.append([f"   {r['account'].code} {r['account'].name}", r['original'], r['final'], r['actual'], r['variance'], float(r['pct']) / 100 if r['pct'] is not None else None])
                for c in ws[ws.max_row][1:5]:
                    c.number_format = num
                ws[ws.max_row][5].number_format = '0.0%'

    ws = sheet('PPE schedule', 'Property, plant and equipment movement (IPSAS 17)', f"Year ended {pack['end']:%d %B %Y}")
    ws.append(['Category', 'Cost b/f', 'Additions', 'Disposals', 'Cost c/f', 'Dep. b/f', 'Charge', 'On disposals', 'Dep. c/f', 'NBV'])
    for r in pack['ppe'] + ([dict(category='Total', **pack['ppe_tot'])] if pack['ppe'] else []):
        ws.append([r['category']] + [r[k] for k in ('cost_bf', 'additions', 'disposals', 'cost_cf', 'dep_bf', 'charge', 'dep_disposals', 'dep_cf', 'nbv')])
        for c in ws[ws.max_row][1:]:
            c.number_format = num

    ws = sheet('Asset register', 'Fixed asset register', f"As at {pack['end']:%d %B %Y}")
    ws.append(['Tag', 'Description', 'Category', 'Location', 'Acquired', 'Cost', 'Accumulated depreciation', 'Net book value', 'Funding', 'Status'])
    for a in pack['assets']:
        ws.append([a.tag, a.description, a.get_category_display(), a.location, a.acquisition_date, a.cost, a.accumulated_depreciation, a.net_book_value,
                   a.get_funding_display(), a.get_status_display()])
        for c in ws[ws.max_row][5:8]:
            c.number_format = num

    ws = sheet('Receivables ageing', 'Receivables ageing and impairment', f"As at {pack['end']:%d %B %Y}")
    ws.append(['Age', 'Gross', 'Rate %', 'Allowance'])
    for b in pack['receivables']['buckets']:
        ws.append([b['label'], b['gross'], b['rate'], b['allowance']])

    ws = sheet('Grants', 'Transfers and grants (IPSAS 23)', f"Year ended {pack['end']:%d %B %Y}")
    ws.append(['Date', 'Grantor', 'Type', 'Received', 'Recognised', 'Unspent'])
    for r in pack['grants']['rows']:
        ws.append([r['g'].date, r['g'].grantor, r['g'].get_grantor_type_display(), r['received'], r['recognised'], r['unspent']])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
