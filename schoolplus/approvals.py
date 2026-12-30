"""One approvals inbox. It only gathers what is waiting and links to each item's own page, where the existing approval rules apply
(who may approve, amount limits, nobody approves their own request). Nothing is approved from here."""
from django.urls import reverse
from django.utils import timezone

from school.access_control import request_has_permission
from school.finance_extra_views import can_approve_amount


def _age(dt):
    if not dt:
        return ''
    days = (timezone.now() - dt).days if hasattr(dt, 'hour') else (timezone.localdate() - dt).days
    return 'today' if days <= 0 else ('1 day' if days == 1 else f'{days} days')


def gather(request):
    """([{key, title, perm_note, link, items: [{what, who, amount, waiting, url, note}]}], [follow-ups same shape])."""
    from boarding.models import Exeat
    from bursaries.models import BursaryAward
    from community.models import LeaveRequest
    from fintech.models import Budget
    from payroll.models import PayrollRun
    from school.models import PaymentVoucher, PurchaseOrder
    user = request.user
    has = lambda p: request_has_permission(request, p)
    groups, follow = [], []

    if has('leave.approve'):
        items = [{'what': f'{r.leave_type} · {r.start_date:%d %b} to {r.end_date:%d %b} ({r.days} day{"s" if r.days != 1 else ""})', 'who': r.staff.full_name, 'amount': '', 'waiting': _age(r.created_at),
                  'url': reverse('leave_list'), 'note': ''}
                 for r in LeaveRequest.objects.filter(status='PENDING').select_related('staff', 'leave_type').order_by('created_at') if r.staff.user_id != user.pk]
        groups.append({'key': 'leave', 'title': 'Staff leave', 'link': reverse('leave_list'), 'items': items})
    if has('payroll.approve'):
        items = [{'what': f'Payroll for {r.label}', 'who': r.created_by.get_username() if r.created_by else '', 'amount': '', 'waiting': _age(r.created_at), 'url': reverse('payroll_run', args=[r.pk]), 'note': ''}
                 for r in PayrollRun.objects.filter(status='DRAFT').select_related('created_by').order_by('created_at')]
        first = PayrollRun.objects.filter(status='DRAFT').order_by('created_at').first()
        groups.append({'key': 'payroll', 'title': 'Payroll runs', 'link': reverse('payroll_run', args=[first.pk]) if first else '', 'items': items})
    if has('finance.manage'):
        vitems = []
        for v in PaymentVoucher.objects.filter(status='SUBMITTED').select_related('supplier', 'created_by').order_by('created_at'):
            if v.created_by_id == user.pk:
                continue
            ok = can_approve_amount(user, v.amount, 'voucher')
            vitems.append({'what': f'Voucher {v.voucher_number}: {v.description[:60] or "payment"}', 'who': v.supplier.name if v.supplier_id else (v.created_by.get_username() if v.created_by else ''), 'amount': v.amount,
                           'waiting': _age(v.created_at), 'url': reverse('voucher_list'), 'note': '' if ok else 'Above your approval limit'})
        groups.append({'key': 'vouchers', 'title': 'Payment vouchers', 'link': reverse('voucher_list'), 'items': vitems})
        pitems = []
        for po in PurchaseOrder.objects.filter(status='SUBMITTED').select_related('supplier', 'created_by').order_by('created_at'):
            if po.created_by_id == user.pk:
                continue
            ok = can_approve_amount(user, po.total, 'po')
            pitems.append({'what': f'Purchase order {po.order_number}', 'who': po.supplier.name if po.supplier_id else '', 'amount': po.total, 'waiting': _age(po.created_at),
                           'url': reverse('purchase_order_list'), 'note': '' if ok else 'Above your approval limit'})
        groups.append({'key': 'orders', 'title': 'Purchase orders', 'link': reverse('purchase_order_list'), 'items': pitems})
    if has('budgets.manage'):
        items = [{'what': f'Budget: {b.name} ({b.start_date:%b %Y} to {b.end_date:%b %Y})', 'who': '', 'amount': '', 'waiting': _age(b.created_at), 'url': reverse('budget_detail', args=[b.pk]), 'note': ''}
                 for b in Budget.objects.filter(status='DRAFT').order_by('created_at')]
        groups.append({'key': 'budgets', 'title': 'Budgets awaiting approval', 'link': reverse('budget_list'), 'items': items})
    if has('boarding.manage'):
        items = [{'what': f'{x.get_kind_display()}: {x.reason[:50]}', 'who': x.student.full_name, 'amount': '', 'waiting': _age(x.created_at), 'url': reverse('boarding_exeats'),
                  'note': f'leaves {timezone.localtime(x.leave_at):%d %b %H:%M}'} for x in Exeat.objects.filter(status='REQUESTED').select_related('student').order_by('leave_at')]
        groups.append({'key': 'exeats', 'title': 'Exeats and boarding leave', 'link': reverse('boarding_exeats'), 'items': items})
    if has('bursaries.view'):
        # Bursary awards have no approval step in this system; the ones still waiting for the sponsor's money are listed as follow-ups.
        items = [{'what': f'{a.sponsor}: {a.get_status_display().lower()}', 'who': a.student.full_name, 'amount': a.amount - a.received, 'waiting': _age(a.awarded_on), 'url': reverse('bursary_home'), 'note': ''}
                 for a in BursaryAward.objects.filter(status__in=('PLEDGED', 'PART')).select_related('student', 'sponsor').order_by('awarded_on')]
        follow.append({'key': 'bursary', 'title': 'Bursaries still waiting for the sponsor\'s money', 'link': reverse('bursary_home'), 'items': items})
    return groups, follow
