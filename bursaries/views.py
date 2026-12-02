"""Bursaries & sponsors: awards, sponsor statements (PDF / Excel) and remittances."""
from decimal import Decimal
from io import BytesIO

from django import forms
from django.contrib import messages
from django.db.models import Sum, Q
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from school.access_control import permission_required, request_has_permission
from school.models import Student, Term
from school.simple_page import page, style, badge, link, button, post_button, money, DateInput
from .models import Sponsor, BursaryAward, SponsorRemittance, Z
from . import services

NAV = [('bursary_home', 'Awards'), ('sponsor_list', 'Sponsors & statements')]
TONE = {'PLEDGED': 'warn', 'PART': 'info', 'PAID': 'ok', 'CANCELLED': 'muted'}


def _terms():
    return Term.objects.select_related('academic_year').order_by('-start_date')


class AwardForm(forms.ModelForm):
    class Meta:
        model = BursaryAward
        fields = ['student', 'sponsor', 'term', 'amount', 'reference', 'awarded_on', 'notes']
        widgets = {'awarded_on': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').select_related('class_level').order_by('class_level__name', 'last_name')
        self.fields['sponsor'].queryset = Sponsor.objects.filter(active=True)
        self.fields['sponsor'].empty_label = 'School bursary / fee waiver (apply now)'
        self.fields['term'].queryset = _terms()
        from transport.services import current_term
        self.fields['term'].initial = current_term()
        style(self)


class SponsorForm(forms.ModelForm):
    class Meta:
        model = Sponsor
        fields = ['name', 'kind', 'contact_person', 'phone', 'email', 'address', 'notes', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


class RemitForm(forms.ModelForm):
    class Meta:
        model = SponsorRemittance
        fields = ['date', 'amount', 'method', 'reference', 'notes']
        widgets = {'date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


@permission_required('bursaries.view')
def home(request):
    can = request_has_permission(request, 'bursaries.manage')
    form = AwardForm(request.POST or None) if can else None
    if request.method == 'POST' and can:
        if request.POST.get('cancel'):
            a = get_object_or_404(BursaryAward, pk=request.POST['cancel'], status='PLEDGED', received=0)
            a.status = 'CANCELLED'
            a.save(update_fields=['status', 'updated_at'])
            messages.success(request, 'Pledge cancelled.')
            return redirect('bursary_home')
        if form.is_valid():
            a = form.save(commit=False)
            a.awarded_by = request.user
            a.save()
            if a.internal:
                p = services.apply_internal(a, request.user)
                messages.success(request, f'Bursary of KES {a.amount:,.2f} applied to {a.student.full_name}\'s fees (receipt {p.receipt_number}).')
            else:
                messages.success(request, f'Pledge of KES {a.amount:,.2f} from {a.sponsor.name} recorded. It reduces the fee balance when the sponsor remits.')
            return redirect('bursary_home')
    qs = BursaryAward.objects.select_related('student', 'student__class_level', 'sponsor', 'term')
    st, q = request.GET.get('status', ''), (request.GET.get('q') or '').strip()
    if st:
        qs = qs.filter(status=st)
    if q:
        qs = qs.filter(Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q) | Q(student__admission_number__icontains=q) | Q(sponsor__name__icontains=q))
    csrf = get_token(request)
    rows = [[a.awarded_on.strftime('%d %b %Y'), link(reverse('student_statement', args=[a.student_id]), a.student.full_name), str(a.student.class_level), a.source, str(a.term),
             money(a.amount), money(a.received), money(a.outstanding), badge(a.get_status_display(), TONE[a.status]),
             post_button('', 'Cancel', csrf, 'btn btn-link btn-sm text-danger', 'Cancel this pledge?', {'cancel': a.pk}) if can and a.status == 'PLEDGED' and not a.received else '']
            for a in qs[:400]]
    live = BursaryAward.objects.exclude(status='CANCELLED')
    agg = live.aggregate(t=Sum('amount'), r=Sum('received'))
    kpis = [('Awards', live.count()), ('Total awarded (KES)', f'{agg["t"] or 0:,.0f}'), ('Received / applied (KES)', f'{agg["r"] or 0:,.0f}'),
            ('Pledges outstanding (KES)', f'{(agg["t"] or 0) - (agg["r"] or 0):,.0f}', '#b45309'), ('Sponsors', Sponsor.objects.filter(active=True).count())]
    tabs = ''.join(f'<a class="{"on" if st == k else ""}" href="?status={k}">{v}</a>' for k, v in [('', 'All')] + BursaryAward.STATUS)
    search = (f'<form class="d-flex gap-2 mb-3" method="get"><input type="hidden" name="status" value="{escape(st)}"><input name="q" value="{escape(q)}" class="form-control form-control-sm" '
              'style="max-width:260px" placeholder="Learner or sponsor"><button class="btn btn-sm btn-soft">Search</button></form>')
    return page(request, kicker='Fees', title='Bursaries & sponsorships', intro='A school bursary reduces the fee balance immediately. A sponsor pledge reduces it when the sponsor pays — bill sponsors from their statement.',
                nav=NAV, active='bursary_home', kpis=kpis, extra_html=f'<nav class="an-tabs" style="border:0;margin-bottom:8px">{tabs}</nav>{search}',
                table={'headers': ['Date', 'Learner', 'Class', 'Source', 'Term', 'Award', 'Received', 'Outstanding', 'Status', ''], 'rows': rows, 'numeric': {5, 6, 7},
                       'empty': 'No bursaries yet.'},
                form=form, form_title='Award a bursary', form_submit='Save award', form_note='Pick a sponsor for CDF, county, NGO and other external bursaries.')


@permission_required('bursaries.view')
def sponsor_list(request):
    can = request_has_permission(request, 'bursaries.manage')
    edit = Sponsor.objects.filter(pk=request.GET.get('edit') or 0).first()
    form = SponsorForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can and form.is_valid():
        s = form.save()
        messages.success(request, f'{s.name} saved.')
        return redirect('sponsor_detail', pk=s.pk)
    rows = []
    for s in Sponsor.objects.all():
        aw = s.awards.exclude(status='CANCELLED').aggregate(t=Sum('amount'), r=Sum('received'))
        t, r = aw['t'] or Z, aw['r'] or Z
        rows.append([link(reverse('sponsor_detail', args=[s.pk]), s.name, 'fw-semibold'), s.get_kind_display(), f'{s.contact_person} {s.phone}'.strip() or '—',
                     s.awards.exclude(status='CANCELLED').values('student').distinct().count(), money(t), money(r), money(t - r), button(f'?edit={s.pk}', 'Edit') if can else ''])
    return page(request, kicker='Fees', title='Sponsors', intro='Open a sponsor to print its statement (PDF / Excel) and record remittances.', nav=NAV, active='sponsor_list',
                table={'headers': ['Sponsor', 'Type', 'Contact', 'Learners', 'Pledged', 'Received', 'Balance due', ''], 'rows': rows, 'numeric': {3, 4, 5, 6}, 'empty': 'No sponsors yet.'},
                form=form, form_title=f'Edit {edit.name}' if edit else 'Add a sponsor', form_submit='Save sponsor')


def _statement_rows(sponsor, term_id=None):
    qs = sponsor.awards.exclude(status='CANCELLED').select_related('student', 'student__class_level', 'student__stream', 'term').order_by('student__class_level__name', 'student__last_name')
    if term_id:
        qs = qs.filter(term_id=term_id)
    return list(qs)


@permission_required('bursaries.view')
def sponsor_detail(request, pk):
    s = get_object_or_404(Sponsor, pk=pk)
    can = request_has_permission(request, 'bursaries.manage')
    term_id = request.GET.get('term') or ''
    term_id = int(term_id) if term_id.isdigit() else None
    fmt = request.GET.get('format')
    if fmt in ('pdf', 'xlsx'):
        awards = _statement_rows(s, term_id)
        return _statement_pdf(request, s, awards, term_id) if fmt == 'pdf' else _statement_xlsx(request, s, awards)
    form = RemitForm(request.POST or None) if can and not s.internal else None
    if request.method == 'POST' and can and form and form.is_valid():
        rem = form.save(commit=False)
        rem.sponsor, rem.recorded_by = s, request.user
        rem.save()
        made = services.apply_remittance(rem, request.user)
        msg = f'Remittance {rem.reference} of KES {rem.amount:,.2f} recorded and credited to {len(made)} learner(s).'
        if rem.unapplied > 0:
            msg += f' KES {rem.unapplied:,.2f} is unapplied — add pledges for this sponsor, then use "Apply" below.'
        messages.success(request, msg)
        return redirect('sponsor_detail', pk=s.pk)
    if request.method == 'POST' and can and request.POST.get('apply'):
        rem = get_object_or_404(SponsorRemittance, pk=request.POST['apply'], sponsor=s)
        made = services.apply_remittance(rem, request.user)
        messages.success(request, f'Applied to {len(made)} learner(s).')
        return redirect('sponsor_detail', pk=s.pk)
    awards = _statement_rows(s, term_id)
    a_rows = [[a.student.admission_number, a.student.full_name, f'{a.student.class_level} {a.student.stream or ""}', str(a.term), money(a.amount), money(a.received), money(a.outstanding),
               badge(a.get_status_display(), TONE[a.status])] for a in awards]
    csrf = get_token(request)
    r_rows = [[r.date.strftime('%d %b %Y'), r.reference, r.get_method_display(), money(r.amount), money(r.applied),
               post_button('', 'Apply', csrf, 'btn btn-soft btn-sm', '', {'apply': r.pk}) if can and r.unapplied > 0 else ''] for r in s.remittances.all()]
    tot = sum((a.amount for a in awards), Z)
    rec = sum((a.received for a in awards), Z)
    terms = _terms()
    q = f'&term={term_id}' if term_id else ''
    filt = ('<form method="get" class="d-flex gap-2 mb-3 no-print"><select name="term" class="form-select form-select-sm" style="max-width:240px"><option value="">All terms</option>'
            + ''.join(f'<option value="{t.pk}" {"selected" if t.pk == term_id else ""}>{escape(str(t))}</option>' for t in terms) + '</select><button class="btn btn-sm btn-soft">Show</button></form>')
    return page(request, kicker='Sponsor', title=s.name, intro=f'{s.get_kind_display()} · {escape(s.contact_person)} {escape(s.phone)} {escape(s.email)}',
                nav=NAV, active='sponsor_list', kpis=[('Learners', len({a.student_id for a in awards})), ('Pledged (KES)', f'{tot:,.0f}'), ('Received (KES)', f'{rec:,.0f}'),
                                                      ('Balance due (KES)', f'{tot - rec:,.0f}', '#b45309')],
                actions=[(reverse('sponsor_detail', args=[s.pk]) + '?format=pdf' + q, 'Statement PDF', 'btn btn-primary btn-sm', True),
                         (reverse('sponsor_detail', args=[s.pk]) + '?format=xlsx' + q, 'Statement Excel')],
                extra_html=filt,
                tables=[{'title': 'Sponsored learners', 'headers': ['Adm', 'Learner', 'Class', 'Term', 'Pledged', 'Received', 'Due', 'Status'], 'rows': a_rows, 'numeric': {4, 5, 6},
                         'empty': 'No pledges for this sponsor yet. Award bursaries from the Awards tab.'},
                        {'title': 'Remittances', 'headers': ['Date', 'Reference', 'Method', 'Amount', 'Applied', ''], 'rows': r_rows, 'numeric': {3, 4}, 'empty': 'No remittances yet.'}],
                form=form, form_title='Record a remittance', form_submit='Record & credit learners',
                form_note='The amount is split across this sponsor\'s open pledges, oldest first, and each learner gets a receipt.')


def _statement_pdf(request, sponsor, awards, term_id):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    school = getattr(request, 'current_school', None)
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm, title=f'Statement {sponsor.name}')
    ss = getSampleStyleSheet()
    story = [Paragraph(f'<b>{escape(school.name if school else "School")}</b>', ss['Title'])]
    if school:
        story.append(Paragraph(escape(' · '.join(x for x in [school.address, school.phone, school.email] if x)), ss['Normal']))
    story += [Spacer(1, 6), Paragraph(f'<b>SPONSOR STATEMENT</b> — {escape(sponsor.name)}', ss['Heading2']),
              Paragraph(f'Date: {timezone.localdate():%d %B %Y}' + (f' · Term: {escape(str(awards[0].term))}' if term_id and awards else ''), ss['Normal']), Spacer(1, 8)]
    data = [['#', 'Adm no.', 'Learner', 'Class', 'Term', 'Pledged', 'Received', 'Due']]
    for i, a in enumerate(awards, 1):
        data.append([i, a.student.admission_number, a.student.full_name[:28], f'{a.student.class_level} {a.student.stream or ""}'[:16], a.term.name, f'{a.amount:,.2f}', f'{a.received:,.2f}', f'{a.outstanding:,.2f}'])
    tot, rec = sum((a.amount for a in awards), Z), sum((a.received for a in awards), Z)
    data.append(['', '', 'TOTAL', '', '', f'{tot:,.2f}', f'{rec:,.2f}', f'{tot - rec:,.2f}'])
    t = Table(data, repeatRows=1, colWidths=[8 * mm, 24 * mm, 46 * mm, 24 * mm, 18 * mm, 22 * mm, 22 * mm, 22 * mm])
    t.setStyle(TableStyle([('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 8.5), ('FONT', (0, 1), (-1, -1), 'Helvetica', 8.5), ('FONT', (0, -1), (-1, -1), 'Helvetica-Bold', 8.5),
                           ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f766e')), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white), ('ALIGN', (5, 0), (-1, -1), 'RIGHT'),
                           ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#cbd5e1')), ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#f1f5f9')])]))
    story += [t, Spacer(1, 12)]
    pay = []
    try:
        from fintech.models import MpesaConfig
        c = MpesaConfig.objects.filter(active=True).first()
        if c and c.shortcode:
            pay.append(f'M-Pesa {c.get_shortcode_type_display() if hasattr(c, "get_shortcode_type_display") else ""} {c.shortcode}, account: learner admission number')
    except Exception:
        pass
    story.append(Paragraph(f'<b>Amount due: KES {tot - rec:,.2f}</b>. Please remit and quote this statement. ' + escape('; '.join(pay)), ss['Normal']))
    story += [Spacer(1, 24), Paragraph('Bursar: ____________________ &nbsp;&nbsp; Principal: ____________________ &nbsp;&nbsp; School stamp', ss['Normal'])]
    doc.build(story)
    r = HttpResponse(buf.getvalue(), content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="sponsor-statement-{sponsor.pk}.pdf"'
    return r


def _statement_xlsx(request, sponsor, awards):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Statement'
    school = getattr(request, 'current_school', None)
    ws.append([school.name if school else 'School'])
    ws.append([f'Sponsor statement — {sponsor.name} — {timezone.localdate():%d %b %Y}'])
    ws.append([])
    ws.append(['Adm no.', 'Learner', 'Class', 'Stream', 'Term', 'Pledged', 'Received', 'Due', 'Status'])
    for c in list(ws[1]) + list(ws[4]):
        c.font = Font(bold=True)
    for a in awards:
        ws.append([a.student.admission_number, a.student.full_name, str(a.student.class_level), str(a.student.stream or ''), str(a.term), float(a.amount), float(a.received),
                   float(a.outstanding), a.get_status_display()])
    n = ws.max_row
    ws.append(['', 'TOTAL', '', '', '', f'=SUM(F5:F{n})', f'=SUM(G5:G{n})', f'=SUM(H5:H{n})'])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for col, w in zip('ABCDEFGHI', (14, 28, 12, 10, 18, 12, 12, 12, 22)):
        ws.column_dimensions[col].width = w
    buf = BytesIO()
    wb.save(buf)
    r = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = f'attachment; filename="sponsor-statement-{sponsor.pk}.xlsx"'
    return r
