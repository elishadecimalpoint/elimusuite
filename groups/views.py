"""Combined dashboard for a group of schools. Reads each school's figures directly (all_objects) — read-only."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone

from school.models import SchoolProfile
from school.simple_page import page, style, badge, link, button, money
from .models import SchoolGroup

Z = Decimal('0')


def _groups_for(user):
    return SchoolGroup.objects.all() if user.is_superuser else SchoolGroup.objects.filter(admins=user)


def school_stats(school):
    from school.models import Student, StaffMember, FeeCharge, Payment
    sid = school.pk
    st = Student.all_objects.filter(school_id=sid, status='ACTIVE')
    charged = FeeCharge.all_objects.filter(school_id=sid).aggregate(t=Sum('amount'))['t'] or Z
    paid = Payment.all_objects.filter(school_id=sid, status='ACTIVE').aggregate(t=Sum('amount'))['t'] or Z
    month = timezone.localdate().replace(day=1)
    month_paid = Payment.all_objects.filter(school_id=sid, status='ACTIVE', payment_date__gte=month).aggregate(t=Sum('amount'))['t'] or Z
    out = {'school': school, 'learners': st.count(), 'girls': st.filter(gender='F').count(), 'boys': st.filter(gender='M').count(),
           'staff': StaffMember.all_objects.filter(school_id=sid, active=True).count(), 'charged': charged, 'paid': paid, 'balance': charged - paid,
           'rate': (paid / charged * 100) if charged else None, 'month_paid': month_paid}
    try:
        from boarding.models import Allocation
        out['boarders'] = Allocation.all_objects.filter(school_id=sid, active=True).count()
    except Exception:
        out['boarders'] = 0
    try:
        from welfare.models import DisciplineCase
        out['cases'] = DisciplineCase.all_objects.filter(school_id=sid, status='OPEN').count()
    except Exception:
        out['cases'] = 0
    try:
        from payroll.models import PayrollRun, Payslip
        run = PayrollRun.all_objects.filter(school_id=sid, status__in=['APPROVED', 'PAID']).order_by('-year', '-month').first()
        out['payroll'] = Payslip.all_objects.filter(run=run).aggregate(t=Sum('net'))['t'] if run else None
    except Exception:
        out['payroll'] = None
    try:
        from analytics.models import ExamAnalysis  # optional
    except Exception:
        pass
    return out


@login_required
def group_home(request):
    groups = _groups_for(request.user)
    if not groups.exists() and not request.user.is_superuser:
        raise Http404
    if groups.count() == 1 and not request.user.is_superuser:
        return redirect('group_dashboard', pk=groups.first().pk)
    form = None
    if request.user.is_superuser:
        form = style(GroupForm(request.POST or None))
        if request.method == 'POST' and form.is_valid():
            g = form.save()
            messages.success(request, f'Group {g.name} created.')
            return redirect('group_dashboard', pk=g.pk)
    rows = [[link(reverse('group_dashboard', args=[g.pk]), g.name, 'fw-semibold'), g.description or '—', g.schools.count(), ', '.join(u.username for u in g.admins.all()[:5]) or '—']
            for g in groups.prefetch_related('admins')]
    return page(request, kicker='Groups of schools', title='School groups', intro='A group (sponsor, diocese, chain of schools or sub-county office) sees one combined dashboard across its schools.',
                table={'headers': ['Group', 'About', 'Schools', 'Group admins'], 'rows': rows, 'numeric': {2}, 'empty': 'No groups yet.'},
                form=form, form_title='Create a group', form_submit='Create group')


class GroupForm(forms.ModelForm):
    class Meta:
        model = SchoolGroup
        fields = ['name', 'description', 'schools', 'admins']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['schools'].queryset = SchoolProfile.objects.order_by('name')
        self.fields['admins'].queryset = get_user_model().objects.filter(is_active=True).order_by('username')
        self.fields['schools'].widget.attrs['size'] = 8
        self.fields['admins'].widget.attrs['size'] = 8


@login_required
def group_dashboard(request, pk):
    g = get_object_or_404(_groups_for(request.user), pk=pk)
    if request.user.is_superuser and request.method == 'POST':
        form = style(GroupForm(request.POST, instance=g))
        if form.is_valid():
            form.save()
            messages.success(request, 'Group updated.')
            return redirect('group_dashboard', pk=g.pk)
    else:
        form = style(GroupForm(instance=g)) if request.user.is_superuser else None
    stats = [school_stats(s) for s in g.schools.order_by('name')]
    if request.GET.get('export') == 'xlsx':
        return _export(g, stats)
    tot = {k: sum((x[k] or 0 for x in stats), 0) for k in ('learners', 'girls', 'boys', 'staff', 'boarders', 'charged', 'paid', 'balance', 'month_paid', 'cases')}
    rate = (tot['paid'] / tot['charged'] * 100) if tot['charged'] else None
    rows = []
    for x in sorted(stats, key=lambda x: -(x['rate'] or 0)):
        r = x['rate']
        rows.append([x['school'].name, badge(x['school'].get_status_display(), 'ok' if x['school'].status == 'ACTIVE' else 'warn'), x['learners'], f"{x['girls']}/{x['boys']}",
                     x['boarders'], x['staff'], money(x['charged']), money(x['paid']), money(x['balance']),
                     badge(f'{r:.0f}%', 'ok' if r >= 75 else ('warn' if r >= 50 else 'bad')) if r is not None else '—', money(x['month_paid']),
                     money(x['payroll']) if x['payroll'] is not None else '—', x['cases']])
    rows.append(['TOTAL', '', tot['learners'], f"{tot['girls']}/{tot['boys']}", tot['boarders'], tot['staff'], money(tot['charged']), money(tot['paid']), money(tot['balance']),
                 f'{rate:.0f}%' if rate is not None else '—', money(tot['month_paid']), '', tot['cases']])
    from school.pricing import quote_group, single_price
    q = quote_group(g)
    sub = (f'<div class="es-card es-card-body mb-3 d-flex flex-wrap gap-4 align-items-center"><div><div class="fw-semibold">Annual subscription — group rate</div>'
           f'<div class="small muted">{q["schools"]} school(s) × KES {q["per_school"]:,.0f} (VAT {q["vat_rate"]:g}% included)'
           + (f' · saves KES {q["saving"]:,.0f} against the single-school price of KES {single_price():,.0f}' if q['saving'] else ' · a group needs at least 2 schools for the group rate')
           + f'</div></div><div class="small">Before VAT <b>KES {q["net"]:,.2f}</b><br>VAT <b>KES {q["vat"]:,.2f}</b></div><div class="fs-5 fw-bold">KES {q["total"]:,.2f} / year</div>'
           f'<a class="btn btn-soft btn-sm ms-auto" target="_blank" href="{reverse("group_invoice", args=[g.pk])}">Group invoice (PDF)</a></div>')
    kpis = [('Schools', len(stats)), ('Learners', f"{tot['learners']:,}"), ('Staff', f"{tot['staff']:,}"), ('Fees collected (KES)', f"{tot['paid']:,.0f}"),
            ('Fee balance (KES)', f"{tot['balance']:,.0f}", '#b45309'), ('Collection rate', f'{rate:.0f}%' if rate is not None else '—')]
    return page(request, kicker='Group dashboard', title=g.name, intro=(g.description + ' · ' if g.description else '') + 'Live figures from every school in the group (read-only).',
                kpis=kpis, extra_html=sub, actions=[(reverse('group_dashboard', args=[g.pk]) + '?export=xlsx', 'Export (Excel)')] + ([(reverse('group_home'), 'All groups')] if request.user.is_superuser else []),
                table={'title': 'Schools compared', 'headers': ['School', 'Status', 'Learners', 'Girls/Boys', 'Boarders', 'Staff', 'Fees billed', 'Collected', 'Balance', 'Rate',
                                                                'This month', 'Last payroll (net)', 'Open discipline'],
                       'rows': rows, 'numeric': {2, 4, 5, 6, 7, 8, 10, 11, 12}, 'empty': 'Add schools to this group.'},
                form=form, form_title='Group settings', form_submit='Save group')


def _export(g, stats):
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Schools'
    ws.append([f'{g.name} — combined dashboard {timezone.localdate():%d %b %Y}'])
    ws['A1'].font = Font(bold=True, size=12)
    ws.append(['School', 'Learners', 'Girls', 'Boys', 'Boarders', 'Staff', 'Fees billed', 'Collected', 'Balance', 'Collection %', 'Collected this month', 'Open discipline'])
    for c in ws[2]:
        c.font = Font(bold=True)
    for x in stats:
        ws.append([x['school'].name, x['learners'], x['girls'], x['boys'], x['boarders'], x['staff'], float(x['charged']), float(x['paid']), float(x['balance']),
                   round(float(x['rate']), 1) if x['rate'] is not None else None, float(x['month_paid']), x['cases']])
    ws.column_dimensions['A'].width = 34
    buf = BytesIO()
    wb.save(buf)
    r = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = 'attachment; filename="group-dashboard.xlsx"'
    return r


@login_required
def group_invoice(request, pk):
    from school.pricing import quote_group, invoice_pdf
    g = get_object_or_404(_groups_for(request.user), pk=pk)
    q = quote_group(g)
    year = timezone.localdate().year
    items = [(f'ElimuSuite annual subscription {year}/{year + 1} — {s.name}', 1, q['per_school']) for s in g.schools.order_by('name')]
    number = f'ES-G{g.pk}-{year}'
    pdf = invoice_pdf(to_name=g.name, to_lines=[g.description], items=items, number=number,
                      note=f'Group rate for {q["schools"]} schools. One payment covers every school listed.' if q['schools'] >= 2 else '')
    r = HttpResponse(pdf, content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="{number}.pdf"'
    return r
