"""Stores: item list with balances and reorder alerts, bin card per item, receive / issue / return / adjust, stock report (Excel)."""
from decimal import Decimal
from io import BytesIO

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from school.access_control import permission_required, request_has_permission
from school.simple_page import page, style, badge, link, button, money, DateInput
from .models import StoreItem, StockMovement
from .services import record, StockError

NAV = [('stores_home', 'Items & balances'), ('stores_movements', 'Stock movements')]


class ItemForm(forms.ModelForm):
    opening_qty = forms.DecimalField(label='Opening quantity', required=False, min_value=0, decimal_places=2)
    opening_cost = forms.DecimalField(label='Opening unit cost (KES)', required=False, min_value=0, decimal_places=2)

    class Meta:
        model = StoreItem
        fields = ['name', 'code', 'category', 'unit', 'reorder_level', 'location', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        if self.instance.pk:
            self.fields.pop('opening_qty')
            self.fields.pop('opening_cost')
            self.fields['unit_cost'] = forms.DecimalField(label='Unit cost (KES)', required=False, min_value=0, max_digits=12, decimal_places=2,
                                                          initial=self.instance.avg_cost, help_text='Changes the value of the stock now in store.')
        style(self)


class ListRowForm(forms.Form):
    name = forms.CharField(max_length=120)
    category = forms.ChoiceField(choices=StoreItem.CATEGORY, initial='OTHER')
    unit = forms.CharField(max_length=20, initial='pcs')
    opening_qty = forms.DecimalField(label='Quantity', required=False, min_value=0, max_digits=14, decimal_places=2)
    opening_cost = forms.DecimalField(label='Unit cost (KES)', required=False, min_value=0, max_digits=12, decimal_places=2)
    reorder_level = forms.DecimalField(label='Reorder at', required=False, min_value=0, max_digits=12, decimal_places=2)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


class BaseListFormSet(forms.BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        seen = {n.strip().lower() for n in StoreItem.objects.values_list('name', flat=True)}
        filled = [f for f in self.forms if f.has_changed()]
        if not filled:
            raise forms.ValidationError('Enter at least one item.')
        for f in filled:
            key = f.cleaned_data['name'].strip().lower()
            if key in seen:
                f.add_error('name', 'This item is already listed.')
            seen.add(key)


ListFormSet = forms.formset_factory(ListRowForm, formset=BaseListFormSet, extra=5, max_num=100, validate_max=True)


@permission_required('stores.manage')
def add_list(request):
    formset = ListFormSet(request.POST or None)
    if request.method == 'POST' and formset.is_valid():
        rows = [f.cleaned_data for f in formset.forms if f.has_changed()]
        with transaction.atomic():
            for d in rows:
                item = StoreItem.objects.create(name=d['name'], category=d['category'], unit=d['unit'], reorder_level=d['reorder_level'] or 0)
                if d['opening_qty']:
                    record(item, 'RECEIPT', d['opening_qty'], d['opening_cost'] or 0, request.user, notes='Opening balance')
        messages.success(request, f'{len(rows)} item(s) added.')
        return redirect('stores_home')
    return render(request, 'stores/add_list.html', {'formset': formset})


class MovementForm(forms.Form):
    item = forms.ModelChoiceField(queryset=StoreItem.objects.none())
    kind = forms.ChoiceField(label='Transaction', choices=StockMovement.KIND)
    date = forms.DateField(initial=timezone.localdate, widget=DateInput())
    quantity = forms.DecimalField(decimal_places=2, help_text='Adjustments: negative to reduce stock (e.g. -3 for spoilt or missing).')
    unit_cost = forms.DecimalField(label='Unit cost (KES) — receipts only', required=False, min_value=0, decimal_places=2)
    supplier = forms.CharField(required=False, max_length=120)
    issued_to = forms.CharField(label='Issued to / department', required=False, max_length=120)
    reference = forms.CharField(label='Reference (LPO, delivery note, S11/S13)', required=False, max_length=60)
    notes = forms.CharField(required=False, max_length=200)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['item'].queryset = StoreItem.objects.filter(active=True)
        style(self)

    def clean(self):
        c = super().clean()
        if c.get('kind') == 'RECEIPT' and c.get('unit_cost') in (None, ''):
            self.add_error('unit_cost', 'Enter the unit cost for a receipt.')
        if c.get('kind') == 'ISSUE' and not c.get('issued_to'):
            self.add_error('issued_to', 'Who or which department received the items?')
        return c


def _post_movement(request, form):
    d = form.cleaned_data
    try:
        m = record(d['item'], d['kind'], d['quantity'], d.get('unit_cost'), request.user, date=d['date'], supplier=d.get('supplier', ''),
                   issued_to=d.get('issued_to', ''), reference=d.get('reference', ''), notes=d.get('notes', ''))
    except StockError as e:
        form.add_error('quantity', str(e))
        return None
    messages.success(request, f'{m.get_kind_display()}: {abs(m.quantity):g} {m.item.unit} of {m.item.name}. Balance {m.balance_after:g}.')
    return m


@permission_required('stores.view')
def home(request):
    can = request_has_permission(request, 'stores.manage')
    edit = StoreItem.objects.filter(pk=request.GET.get('edit') or 0).first()
    form = ItemForm(request.POST or None, instance=edit) if can else None
    old_cost = edit.avg_cost if edit else None
    if request.method == 'POST' and can and form.is_valid():
        item = form.save()
        new_cost = form.cleaned_data.get('unit_cost')
        if new_cost is not None and new_cost != old_cost:
            item.avg_cost = new_cost
            item.save(update_fields=['avg_cost', 'updated_at'])
            # A zero-quantity line on the bin card records who changed the cost, and from what.
            StockMovement.objects.create(item=item, kind='ADJUST', quantity=0, unit_cost=new_cost, balance_after=item.quantity,
                                         recorded_by=request.user, notes=f'Unit cost changed from {old_cost:,.2f} to {new_cost:,.2f}')
        q, cost = form.cleaned_data.get('opening_qty'), form.cleaned_data.get('opening_cost')
        if q:
            record(item, 'RECEIPT', q, cost or 0, request.user, notes='Opening balance')
        messages.success(request, f'{item.name} saved.')
        return redirect('stores_home')
    qs = StoreItem.objects.all()
    cat, q = request.GET.get('category', ''), (request.GET.get('q') or '').strip()
    if cat:
        qs = qs.filter(category=cat)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q))
    if request.GET.get('low'):
        qs = [i for i in qs if i.low]
    if request.GET.get('export') == 'xlsx':
        return _export(qs)
    rows = [[link(reverse('stores_item', args=[i.pk]), i.name, 'fw-semibold'), i.code or '—', i.get_category_display(), f'{i.quantity:,.2f} {i.unit}', money(i.avg_cost), money(i.value),
             f'{i.reorder_level:g}' if i.reorder_level else '—', badge('Reorder', 'bad') if i.low else (badge('Out', 'bad') if i.quantity <= 0 else badge('OK', 'ok')),
             button(f'?edit={i.pk}', 'Edit') if can else ''] for i in qs]
    all_items = StoreItem.objects.filter(active=True)
    total_value = sum((i.value for i in all_items), Decimal('0'))
    month = timezone.localdate().replace(day=1)
    issued = StockMovement.objects.filter(kind='ISSUE', date__gte=month)
    kpis = [('Items', all_items.count()), ('Stock value (KES)', f'{total_value:,.0f}'), ('Below reorder level', sum(1 for i in all_items if i.low), '#dc2626'),
            ('Out of stock', all_items.filter(quantity__lte=0).count()), ('Issued this month (KES)', f'{sum((m.value for m in issued), Decimal("0")):,.0f}')]
    filt = ('<form class="es-card es-card-body d-flex gap-2 flex-wrap mb-3 no-print" method="get"><select name="category" class="form-select form-select-sm" style="max-width:200px">'
            '<option value="">All categories</option>' + ''.join(f'<option value="{k}" {"selected" if cat == k else ""}>{v}</option>' for k, v in StoreItem.CATEGORY) +
            f'</select><input name="q" value="{escape(q)}" class="form-control form-control-sm" style="max-width:200px" placeholder="Search item">'
            f'<label class="small d-flex align-items-center gap-1"><input type="checkbox" name="low" value="1" {"checked" if request.GET.get("low") else ""}> Reorder only</label>'
            '<button class="btn btn-sm btn-soft">Filter</button></form>')
    actions = [(reverse('stores_home') + '?export=xlsx', 'Stock report (Excel)')]
    if can:
        actions.insert(0, (reverse('stores_add_list'), 'Add a list of items'))
        actions.insert(0, (reverse('stores_movements'), 'Receive / issue stock', 'btn btn-primary btn-sm'))
    return page(request, kicker='Stores', title='Stores & inventory', intro='Balances update with every receipt, issue, return and stock-take adjustment. Cost is the weighted average.',
                nav=NAV, active='stores_home', kpis=kpis, extra_html=filt, actions=actions,
                table={'headers': ['Item', 'Code', 'Category', 'In store', 'Avg cost', 'Value', 'Reorder at', 'Status', ''], 'rows': rows, 'numeric': {3, 4, 5, 6}, 'empty': 'No items yet.'},
                form=form, form_title=f'Edit {edit.name}' if edit else 'Add an item', form_submit='Save item')


@permission_required('stores.view')
def item(request, pk):
    it = get_object_or_404(StoreItem, pk=pk)
    can = request_has_permission(request, 'stores.manage')
    form = MovementForm(request.POST or None, initial={'item': it}) if can else None
    if request.method == 'POST' and can and form.is_valid() and _post_movement(request, form):
        return redirect('stores_item', pk=it.pk)
    rows = [[m.date.strftime('%d %b %Y'), m.get_kind_display(), f'{m.signed_qty:+,.2f}', money(m.unit_cost), f'{m.balance_after:,.2f}', m.supplier or m.issued_to or '—',
             m.reference or '—', m.notes or '—'] for m in it.movements.all()[:500]]
    return page(request, kicker='Stores · bin card', title=it.name, intro=f'{it.get_category_display()} · {it.quantity:,.2f} {it.unit} in store · avg cost KES {it.avg_cost:,.2f} · value KES {it.value:,.2f}'
                + (' · <b class="text-danger">below reorder level</b>' if it.low else ''), nav=NAV, active='stores_home',
                actions=[(reverse('stores_home') + f'?edit={it.pk}', 'Edit item')],
                table={'headers': ['Date', 'Transaction', 'Qty', 'Unit cost', 'Balance', 'Supplier / issued to', 'Ref', 'Notes'], 'rows': rows, 'numeric': {2, 3, 4}, 'empty': 'No movements yet.'},
                form=form, form_title='Post a transaction', form_submit='Post')


@permission_required('stores.view')
def movements(request):
    can = request_has_permission(request, 'stores.manage')
    form = MovementForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid() and _post_movement(request, form):
        return redirect('stores_movements')
    qs = StockMovement.objects.select_related('item', 'recorded_by')
    kind = request.GET.get('kind', '')
    if kind:
        qs = qs.filter(kind=kind)
    rows = [[m.date.strftime('%d %b %Y'), link(reverse('stores_item', args=[m.item_id]), m.item.name), m.get_kind_display(), f'{m.signed_qty:+,.2f} {m.item.unit}', money(m.value),
             m.supplier or m.issued_to or '—', m.reference or '—', (m.recorded_by.get_full_name() or m.recorded_by.username) if m.recorded_by else '—'] for m in qs[:400]]
    tabs = ''.join(f'<a class="{"on" if kind == k else ""}" href="?kind={k}">{v}</a>' for k, v in [('', 'All')] + StockMovement.KIND)
    return page(request, kicker='Stores', title='Stock movements', nav=NAV, active='stores_movements', extra_html=f'<nav class="an-tabs" style="border:0;margin-bottom:8px">{tabs}</nav>',
                table={'headers': ['Date', 'Item', 'Transaction', 'Qty', 'Value (KES)', 'Supplier / issued to', 'Ref', 'By'], 'rows': rows, 'numeric': {3, 4}, 'empty': 'No movements.'},
                form=form, form_title='Receive / issue stock', form_submit='Post')


def _export(qs):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'Stock report'
    ws.append([f'Stock report — {timezone.localdate():%d %b %Y}'])
    ws['A1'].font = Font(bold=True, size=13)
    ws.append([])
    ws.append(['Code', 'Item', 'Category', 'Unit', 'In store', 'Avg cost', 'Value', 'Reorder level', 'Status'])
    for c in ws[3]:
        c.font = Font(bold=True)
    red = PatternFill('solid', fgColor='FDE2E2')
    total = Decimal('0')
    for i in qs:
        ws.append([i.code, i.name, i.get_category_display(), i.unit, float(i.quantity), float(i.avg_cost), float(i.value), float(i.reorder_level),
                   'Reorder' if i.low else ('Out' if i.quantity <= 0 else 'OK')])
        total += i.value
        if i.low or i.quantity <= 0:
            for c in ws[ws.max_row]:
                c.fill = red
    ws.append(['', 'TOTAL', '', '', '', '', float(total)])
    ws[ws.max_row][1].font = ws[ws.max_row][6].font = Font(bold=True)
    for col, w in zip('ABCDEFGHI', (10, 32, 20, 8, 12, 12, 14, 12, 10)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=4, min_col=5, max_col=7):
        for c in row:
            c.number_format = '#,##0.00'
    buf = BytesIO()
    wb.save(buf)
    r = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = 'attachment; filename="stock-report.xlsx"'
    return r
