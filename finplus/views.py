"""Overdue fees and payment plans, funds and leases."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db import transaction
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import Student, ClassLevel, AuditEvent
from school.portal_services import send_sms
from school.simple_page import page, style, badge, link, button, post_button, money, DateInput
from .models import PaymentPlan, PlanInstalment, Fund, FundTransaction, Lease, LeaseLine
from .services import (student_balance, oldest_overdue_date, build_schedule, plan_progress, post_fund_transaction, build_lease_lines,
                       recognise_finance_lease, post_lease_payment, q)

PLAN_NAV = [('overdue_fees', 'Overdue fees'), ('payment_plans', 'Payment plans')]
FUND_NAV = [('funds_home', 'Funds'), ('fund_transaction_create', 'Record fund money')]
LEASE_NAV = [('leases_home', 'Leases')]
ZERO = Decimal('0.00')


# ================================================================== overdue + plans
def _bucket(days):
    return '1–30 days' if days <= 30 else '31–60 days' if days <= 60 else '61–90 days' if days <= 90 else 'Over 90 days'


@permission_required('finance.view')
def overdue_fees(request):
    today = timezone.localdate()
    can = request_has_permission(request, 'finance.manage')
    class_level = ClassLevel.objects.filter(pk=request.GET.get('class') or 0).first()
    students = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').prefetch_related('guardians')
    if class_level:
        students = students.filter(class_level=class_level)
    active_plans = {p.student_id for p in PaymentPlan.objects.filter(status='ACTIVE')}
    rows, buckets, total = [], {}, ZERO
    for s in students:
        bal = student_balance(s)
        if bal <= 0:
            continue
        since = oldest_overdue_date(s, today)
        if not since:
            continue
        days = (today - since).days
        total += bal
        buckets[_bucket(days)] = buckets.get(_bucket(days), ZERO) + bal
        phone = next((g.phone for g in s.guardians.all() if g.phone), '')
        rows.append((days, [s.full_name, str(s.class_level), money(bal), f'{days} days', _bucket(days), phone or '—',
                            badge('Has a plan', 'info') if s.pk in active_plans else (button(f"{reverse('payment_plan_create')}?student={s.pk}", 'Set up plan') if can else '')]))
    rows = [r for _, r in sorted(rows, key=lambda x: -x[0])]
    if request.method == 'POST' and can and request.POST.get('action') == 'sms':
        n = 0
        for s in students:
            bal = student_balance(s)
            if bal > 0 and oldest_overdue_date(s, today) and s.pk not in active_plans:
                g = next((g for g in s.guardians.all() if g.phone), None)
                if g:
                    send_sms(recipient=g.phone.strip(), user=request.user, message=f'{request.current_school.name}: {s.first_name} has a fee balance of KSh {bal:,.0f}. Please pay or talk to the bursar about a payment plan.'[:480])
                    n += 1
        messages.success(request, f'Reminder SMS sent to {n} parent(s).')
        return redirect(request.get_full_path())
    kpis = [('Learners overdue', len(rows)), ('Total overdue', money(total), '#dc2626')] + [(k, money(v)) for k, v in sorted(buckets.items())]
    opts = ''.join(f'<option value="{c.pk}" {"selected" if class_level and c.pk == class_level.pk else ""}>{escape(c.name)}</option>' for c in ClassLevel.objects.order_by('name'))
    bar = f'<form method="get" class="es-card es-card-body d-flex gap-2 align-items-end mb-3 no-print"><div><label class="small d-block">Class</label><select name="class" class="form-select form-select-sm"><option value="">All</option>{opts}</select></div><button class="btn btn-sm btn-soft">Filter</button></form>'
    sms = mark_safe(f'<form method="post" class="d-inline"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}"><input type="hidden" name="action" value="sms"><button class="btn btn-soft btn-sm" onclick="return confirm(\'SMS every parent with an overdue balance and no plan?\')">SMS reminders</button></form>') if can else ''
    return page(request, kicker='Fees', title='Overdue fees', intro='Learners whose fee became due and is still unpaid, oldest first. Agree a payment plan instead of chasing the whole balance at once.', nav=PLAN_NAV, active='overdue_fees',
                kpis=kpis, extra_html=mark_safe(bar), side_html=sms,
                table={'headers': ['Learner', 'Class', 'Balance', 'Overdue for', 'Age', 'Parent phone', ''], 'rows': rows, 'numeric': {2}, 'empty': 'No overdue fee balances. 🎉'})


class PlanForm(forms.ModelForm):
    class Meta:
        model = PaymentPlan
        fields = ['student', 'total_amount', 'instalments', 'frequency', 'start_date', 'agreed_by', 'note']
        widgets = {'start_date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = Student.objects.filter(status='ACTIVE').select_related('class_level').order_by('class_level__name', 'last_name')
        self.fields['total_amount'].help_text = 'Fills with the learner\'s current balance if left as suggested; you can agree a smaller amount.'
        style(self)

    def clean_instalments(self):
        n = self.cleaned_data['instalments']
        if not 2 <= n <= 12:
            raise forms.ValidationError('Choose between 2 and 12 instalments.')
        return n

    def clean(self):
        d = super().clean()
        s, amt = d.get('student'), d.get('total_amount')
        if s and amt:
            bal = student_balance(s)
            if amt > bal:
                self.add_error('total_amount', f'This is more than the learner owes (KSh {bal:,.2f}).')
            if PaymentPlan.objects.filter(student=s, status='ACTIVE').exists():
                self.add_error('student', 'This learner already has an active payment plan. Cancel or complete it first.')
        return d


@permission_required('finance.view')
def payment_plans(request):
    today = timezone.localdate()
    can = request_has_permission(request, 'finance.manage')
    csrf = get_token(request)
    if request.method == 'POST' and can:
        plan = get_object_or_404(PaymentPlan, pk=request.POST.get('plan'))
        act = request.POST.get('action')
        if act in ('cancel', 'complete'):
            plan.status = 'CANCELLED' if act == 'cancel' else 'COMPLETED'
            plan.save(update_fields=['status', 'updated_at'])
        elif act == 'remind':
            g = plan.student.guardians.exclude(phone='').first()
            if g:
                send_sms(recipient=g.phone.strip(), user=request.user, message=f'{request.current_school.name}: a payment of the agreed fee plan for {plan.student.first_name} is due. Please pay to keep the plan in good standing.'[:480])
                messages.success(request, 'Reminder sent.')
        return redirect('payment_plans')
    rows, active, behind = [], 0, 0
    for p in PaymentPlan.objects.select_related('student', 'student__class_level').prefetch_related('schedule'):
        pr = plan_progress(p, today)
        if p.status == 'ACTIVE' and pr['done']:
            p.status = 'COMPLETED'
            p.save(update_fields=['status', 'updated_at'])
        nxt = next((r['inst'] for r in pr['rows'] if r['state'] != 'PAID'), None)
        state = badge({'ACTIVE': 'Active', 'COMPLETED': 'Completed', 'CANCELLED': 'Cancelled'}[p.status], {'ACTIVE': 'info', 'COMPLETED': 'ok', 'CANCELLED': 'muted'}[p.status])
        if p.status == 'ACTIVE':
            active += 1
            if pr['behind']:
                behind += 1
                state = badge('Behind schedule', 'bad')
        act = ''
        if can and p.status == 'ACTIVE':
            act = post_button('', 'Remind', csrf, fields={'action': 'remind', 'plan': p.pk}) + ' ' + post_button('', 'Cancel', csrf, confirm='Cancel this plan?', fields={'action': 'cancel', 'plan': p.pk})
        rows.append([link(reverse('payment_plan_detail', args=[p.pk]), p.student.full_name), str(p.student.class_level), money(p.total_amount), money(pr['paid']), money(pr['outstanding']),
                     f'{nxt.due_date:%d %b} · {money(nxt.amount)}' if nxt and p.status == 'ACTIVE' else '—', state, mark_safe(act) if act else ''])
    return page(request, kicker='Fees', title='Payment plans', intro='Agreed instalments for fee arrears. Payments recorded on the learner since the plan was agreed count toward the plan automatically.',
                nav=PLAN_NAV, active='payment_plans', kpis=[('Active plans', active), ('Behind schedule', behind, '#dc2626' if behind else None)],
                actions=[(reverse('payment_plan_create'), 'New payment plan', 'btn btn-primary btn-sm')] if can else [],
                table={'headers': ['Learner', 'Class', 'Plan total', 'Paid', 'Outstanding', 'Next instalment', 'Status', ''], 'rows': rows, 'numeric': {2, 3, 4}, 'empty': 'No payment plans yet.'})


@permission_required('finance.manage')
def payment_plan_create(request):
    initial = {'start_date': timezone.localdate() + timezone.timedelta(days=7)}
    sid = request.GET.get('student')
    if sid and Student.objects.filter(pk=sid).exists():
        st = Student.objects.get(pk=sid)
        initial.update(student=st.pk, total_amount=student_balance(st), agreed_by=(st.guardians.first().full_name if st.guardians.exists() else ''))
    form = PlanForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            plan = form.save(commit=False)
            plan.created_by = request.user
            plan.save()
            PlanInstalment.objects.bulk_create([PlanInstalment(school=plan.school, plan=plan, number=n, due_date=d, amount=a)
                                                for n, d, a in build_schedule(plan.total_amount, plan.instalments, plan.start_date, plan.frequency)])
            AuditEvent.objects.create(user=request.user, action='CREATE_PAYMENT_PLAN', model_name='PaymentPlan', object_reference=str(plan.pk),
                                      details=f'{plan.student.admission_number}: KSh {plan.total_amount} in {plan.instalments}')
        messages.success(request, 'Payment plan created.')
        return redirect('payment_plan_detail', pk=plan.pk)
    return page(request, kicker='Fees', title='New payment plan', nav=PLAN_NAV, active='payment_plans', form=form, form_title='Plan details', form_submit='Create plan',
                intro='The total is split into equal instalments; the last one takes any rounding.')


@permission_required('finance.view')
def payment_plan_detail(request, pk):
    p = get_object_or_404(PaymentPlan.objects.select_related('student', 'student__class_level'), pk=pk)
    pr = plan_progress(p, timezone.localdate())
    tone = {'PAID': 'ok', 'OVERDUE': 'bad', 'DUE': 'muted'}
    rows = [[r['inst'].number, r['inst'].due_date.strftime('%d %b %Y'), money(r['inst'].amount), money(r['covered']), badge(r['state'].title(), tone[r['state']])] for r in pr['rows']]
    return page(request, kicker='Payment plan', title=p.student.full_name, intro=f'{p.student.class_level}. Agreed with {p.agreed_by or "—"} on {p.created_on:%d %b %Y}. {p.note}', nav=PLAN_NAV, active='payment_plans',
                kpis=[('Plan total', money(p.total_amount)), ('Paid so far', money(pr['paid']), '#15803d'), ('Outstanding', money(pr['outstanding']), '#dc2626' if pr['outstanding'] else None), ('Status', p.get_status_display())],
                table={'headers': ['#', 'Due', 'Amount', 'Covered by payments', 'Status'], 'rows': rows, 'numeric': {2, 3}})


# ================================================================== funds
class FundForm(forms.ModelForm):
    class Meta:
        model = Fund
        fields = ['name', 'code', 'restricted', 'description', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


class FundTxForm(forms.ModelForm):
    to_fund = forms.ModelChoiceField(queryset=Fund.objects.none(), required=False, label='Transfer to fund', help_text='Only for transfers between funds.')

    class Meta:
        model = FundTransaction
        fields = ['fund', 'date', 'kind', 'amount', 'description', 'category', 'method', 'reference', 'to_fund']
        widgets = {'date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        qs = Fund.objects.filter(active=True)
        self.fields['fund'].queryset = qs
        self.fields['to_fund'].queryset = qs
        self.fields['kind'].choices = [('IN', 'Money received into the fund'), ('OUT', 'Money spent from the fund'), ('TRANSFER_OUT', 'Transfer to another fund')]
        style(self)

    def clean(self):
        d = super().clean()
        f, k, amt = d.get('fund'), d.get('kind'), d.get('amount')
        if k == 'TRANSFER_OUT' and (not d.get('to_fund') or d.get('to_fund') == f):
            self.add_error('to_fund', 'Choose a different fund to transfer to.')
        if k in ('OUT', 'TRANSFER_OUT') and f and amt and f.restricted and amt > f.balance():
            self.add_error('amount', f'This restricted fund only has KSh {f.balance():,.2f}.')
        return d


@permission_required('finance.view')
def funds_home(request):
    can = request_has_permission(request, 'finance.manage')
    edit = Fund.objects.filter(pk=request.GET.get('edit') or 0).first() if can else None
    form = FundForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can and form.is_valid():
        form.save()
        messages.success(request, 'Fund saved.')
        return redirect('funds_home')
    rows, total = [], ZERO
    for f in Fund.objects.all():
        t = f.transactions.all()
        inc = sum((x.amount for x in t if x.kind in ('IN', 'TRANSFER_IN')), ZERO)
        out = sum((x.amount for x in t if x.kind in ('OUT', 'TRANSFER_OUT')), ZERO)
        total += inc - out
        rows.append([link(reverse('fund_detail', args=[f.pk]), f.name), badge('Restricted', 'warn') if f.restricted else 'General', money(inc), money(out), money(inc - out), button(f'?edit={f.pk}', 'Edit') if can else ''])
    return page(request, kicker='Accounts', title='Funds', intro='Keep money for a purpose (capitation, development, boarding, bursary, donor gifts) separate and see what is left in each. Restricted funds cannot be overspent.',
                nav=FUND_NAV, active='funds_home', kpis=[('Funds', len(rows)), ('Total held in funds', money(total))], table={'headers': ['Fund', 'Type', 'Received', 'Spent / moved out', 'Balance', ''], 'rows': rows, 'numeric': {2, 3, 4}, 'empty': 'No funds yet.'},
                form=form, form_title='Edit fund' if edit else 'New fund', form_submit='Save fund')


@permission_required('finance.view')
def fund_detail(request, pk):
    f = get_object_or_404(Fund, pk=pk)
    rows = [[t.date.strftime('%d %b %Y'), t.get_kind_display(), t.description, t.get_method_display() if t.kind in ('IN', 'OUT') else '—', t.reference or '—',
             money(t.amount) if t.kind in ('IN', 'TRANSFER_IN') else '', money(t.amount) if t.kind in ('OUT', 'TRANSFER_OUT') else ''] for t in f.transactions.all()]
    return page(request, kicker='Fund', title=f.name, intro=f.description, nav=FUND_NAV, active='funds_home', kpis=[('Balance', money(f.balance())), ('Type', 'Restricted' if f.restricted else 'General')],
                actions=[(f"{reverse('fund_transaction_create')}?fund={f.pk}", 'Record money in / out', 'btn btn-primary btn-sm')] if request_has_permission(request, 'finance.manage') else [],
                table={'headers': ['Date', 'What', 'Details', 'Method', 'Reference', 'In', 'Out'], 'rows': rows, 'numeric': {5, 6}, 'empty': 'No transactions.'})


@permission_required('finance.manage')
def fund_transaction_create(request):
    form = FundTxForm(request.POST or None, initial={'date': timezone.localdate(), 'fund': request.GET.get('fund')})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            tx = form.save(commit=False)
            tx.recorded_by = request.user
            to = form.cleaned_data.get('to_fund')
            if tx.kind == 'TRANSFER_OUT':
                tx.transfer_group = f'T{timezone.now().timestamp():.0f}'
            tx.save()
            if tx.kind == 'TRANSFER_OUT':
                FundTransaction.objects.create(school=tx.school, fund=to, date=tx.date, kind='TRANSFER_IN', amount=tx.amount, description=f'Transfer from {tx.fund.name}: {tx.description}',
                                               method=tx.method, transfer_group=tx.transfer_group, recorded_by=request.user)
            post_fund_transaction(tx, request.user)
            AuditEvent.objects.create(user=request.user, action='FUND_TRANSACTION', model_name='FundTransaction', object_reference=str(tx.pk), details=f'{tx.fund.name} {tx.kind} KSh {tx.amount}')
        messages.success(request, 'Fund transaction recorded.')
        return redirect('fund_detail', pk=tx.fund_id)
    return page(request, kicker='Accounts', title='Record fund money', nav=FUND_NAV, active='fund_transaction_create', form=form, form_title='Fund transaction', form_submit='Save',
                intro='Money in and spending are posted to the ledger. A transfer between funds only moves the designation, so bank and cash do not change.')


# ================================================================== leases
class LeaseForm(forms.ModelForm):
    class Meta:
        model = Lease
        fields = ['role', 'kind', 'asset', 'counterparty', 'start_date', 'end_date', 'payment', 'frequency', 'deposit', 'discount_rate', 'notes']
        widgets = {'start_date': DateInput(), 'end_date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)

    def clean(self):
        d = super().clean()
        if d.get('start_date') and d.get('end_date') and d['end_date'] <= d['start_date']:
            self.add_error('end_date', 'The lease must end after it starts.')
        if d.get('kind') == 'FINANCE' and d.get('role') == 'LESSOR':
            self.add_error('kind', 'Finance leases are recorded only where the school is the lessee. Use an operating lease for rent you receive.')
        return d


@permission_required('finance.view')
def leases_home(request):
    can = request_has_permission(request, 'finance.manage')
    form = LeaseForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        with transaction.atomic():
            lease = form.save(commit=False)
            lease.created_by = request.user
            pv, lines = build_lease_lines(lease)
            lease.present_value = pv if lease.kind == 'FINANCE' else ZERO
            lease.save()
            LeaseLine.objects.bulk_create([LeaseLine(school=lease.school, lease=lease, **ln) for ln in lines])
            if lease.kind == 'FINANCE':
                recognise_finance_lease(lease, request.user)
                lease.recognised = True
                lease.save(update_fields=['recognised', 'updated_at'])
        messages.success(request, 'Lease recorded' + (' and the asset and lease liability recognised.' if lease.kind == 'FINANCE' else '.'))
        return redirect('lease_detail', pk=lease.pk)
    rows = []
    today = timezone.localdate()
    for l in Lease.objects.prefetch_related('lines'):
        due = [x for x in l.lines.all() if not x.paid_on and x.due_date <= today]
        rows.append([link(reverse('lease_detail', args=[l.pk]), l.asset), l.counterparty, 'Receive' if l.role == 'LESSOR' else 'Pay', l.get_kind_display(), money(l.payment) + f' {l.get_frequency_display().lower()}',
                     f'{l.start_date:%b %Y} – {l.end_date:%b %Y}', badge(f'{len(due)} due', 'bad') if due else badge('Up to date', 'ok')])
    return page(request, kicker='Accounts', title='Leases', intro='Leases the school pays for (buses, equipment, land) and leases it receives rent for (hall, canteen, houses). Finance leases show the asset and liability as IPSAS 13 requires.',
                nav=LEASE_NAV, active='leases_home', table={'headers': ['Asset', 'Other party', 'Pay / receive', 'Type', 'Payment', 'Term', 'Status'], 'rows': rows, 'empty': 'No leases recorded.'},
                form=form, form_title='New lease', form_submit='Record lease')


@permission_required('finance.view')
def lease_detail(request, pk):
    l = get_object_or_404(Lease, pk=pk)
    can = request_has_permission(request, 'finance.manage')
    if request.method == 'POST' and can:
        line = get_object_or_404(LeaseLine, pk=request.POST.get('line'), lease=l, paid_on__isnull=True)
        method = request.POST.get('method') if request.POST.get('method') in dict(Lease.METHOD) else 'BANK'
        with transaction.atomic():
            line.paid_on, line.method, line.reference = timezone.localdate(), method, (request.POST.get('reference') or '')[:100]
            line.save()
            post_lease_payment(line, request.user)
            if not l.lines.filter(paid_on__isnull=True).exists():
                l.status = 'ENDED'
                l.save(update_fields=['status', 'updated_at'])
        messages.success(request, f'Payment {line.number} recorded and posted.')
        return redirect('lease_detail', pk=l.pk)
    csrf = get_token(request)
    fin = l.kind == 'FINANCE'
    rows = []
    for x in l.lines.all():
        paid = badge(f'{"Received" if l.role == "LESSOR" else "Paid"} {x.paid_on:%d %b %Y}', 'ok') if x.paid_on else (badge('Due', 'bad') if x.due_date <= timezone.localdate() else badge('Scheduled'))
        act = ''
        if can and not x.paid_on:
            opts = ''.join(f'<option value="{k}">{v}</option>' for k, v in Lease.METHOD)
            act = mark_safe(f'<form method="post" class="d-flex gap-1"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="line" value="{x.pk}"><select name="method" class="form-select form-select-sm" style="width:100px">{opts}</select>'
                            f'<input name="reference" class="form-control form-control-sm" placeholder="Ref" style="width:90px"><button class="btn btn-sm btn-soft">{"Record receipt" if l.role == "LESSOR" else "Record payment"}</button></form>')
        row = [x.number, x.due_date.strftime('%d %b %Y'), money(x.payment)] + ([money(x.interest), money(x.principal), money(x.closing_balance)] if fin else []) + [paid, act]
        rows.append(row)
    heads = ['#', 'Due', 'Payment'] + (['Interest', 'Principal', 'Balance after'] if fin else []) + ['Status', '']
    kpis = [('Payment', f'{money(l.payment)} {l.get_frequency_display().lower()}'), ('Term', f'{l.start_date:%d %b %Y} – {l.end_date:%d %b %Y}')]
    if fin:
        kpis.append(('Recognised (present value)', money(l.present_value)))
    if l.deposit:
        kpis.append(('Deposit', money(l.deposit)))
    return page(request, kicker='Lease', title=l.asset, intro=f'{"Lessee" if l.role == "LESSEE" else "Lessor"}: {l.counterparty}. {l.get_kind_display()}. {l.notes}', nav=LEASE_NAV, active='leases_home', kpis=kpis,
                table={'headers': heads, 'rows': rows, 'numeric': set(range(2, 6)) if fin else {2}})
