"""Vehicles under expenditure.

Fuel, repairs, servicing, tyres, insurance and licences are captured as expenditure against a vehicle (and post to the
ledger like any other expense). A vehicle can also be ticked "Earns income" so that payments for goods carried, hire or
charter work are recorded against it and posted as vehicle income.
"""
import csv
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db.models import Sum, Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, format_html_join
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.gl_services import post_expense, post_vehicle_income
from school.models import Vehicle, Expense, VehicleIncome, AuditEvent
from school.simple_page import page, style, badge, link, button, money, DateInput

ZERO = Decimal('0.00')
NAV = [('fleet_home', 'Vehicles'), ('fleet_costs', 'Fuel, repairs & costs'), ('fleet_income_list', 'Vehicle income'), ('expense_list', 'All expenses')]
COST_TONE = {'FUEL': 'info', 'REPAIR': 'bad', 'SERVICE': 'warn', 'TYRES': 'warn', 'INSURANCE': 'muted', 'LICENCE': 'muted', 'PARKING': 'muted', 'OTHER': 'muted'}


def _period(request):
    def parse(v):
        try:
            return timezone.datetime.strptime(v, '%Y-%m-%d').date() if v else None
        except ValueError:
            return None
    return parse(request.GET.get('start')), parse(request.GET.get('end'))


def _filter_bar(request, start, end, extra=''):
    return ('<form class="es-card es-card-body d-flex gap-2 flex-wrap align-items-end mb-3 no-print" method="get">'
            f'<div><label class="small d-block">From</label><input type="date" name="start" value="{start or ""}" class="form-control form-control-sm"></div>'
            f'<div><label class="small d-block">To</label><input type="date" name="end" value="{end or ""}" class="form-control form-control-sm"></div>{extra}'
            '<button class="btn btn-sm btn-soft">Filter</button></form>')


def _costs(start=None, end=None, vehicle=None):
    qs = Expense.objects.filter(vehicle__isnull=False).select_related('vehicle')
    if vehicle:
        qs = qs.filter(vehicle=vehicle)
    if start:
        qs = qs.filter(date__gte=start)
    if end:
        qs = qs.filter(date__lte=end)
    return qs


def _income(start=None, end=None, vehicle=None):
    qs = VehicleIncome.objects.select_related('vehicle')
    if vehicle:
        qs = qs.filter(vehicle=vehicle)
    if start:
        qs = qs.filter(date__gte=start)
    if end:
        qs = qs.filter(date__lte=end)
    return qs


def efficiency(entries):
    """Fuel economy from consecutive fill-ups: distance between the first and last odometer reading over the litres
    bought after the first fill-up. Returns (km, litres, km_per_litre) or None when there is not enough data."""
    fills = sorted([e for e in entries if e.vehicle_cost_type == 'FUEL' and e.litres and e.odometer_km], key=lambda e: (e.odometer_km, e.date))
    if len(fills) < 2:
        return None
    km = fills[-1].odometer_km - fills[0].odometer_km
    litres = sum((e.litres for e in fills[1:]), ZERO)
    if km <= 0 or litres <= 0:
        return None
    return km, litres, (Decimal(km) / litres).quantize(Decimal('0.01'))


def _alerts(vehicles):
    out = []
    for v in vehicles:
        for label in v.expiring():
            out.append(f'{v.registration}: {label} expires soon or has expired')
    return out


# ------------------------------------------------------------------ vehicles
class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ['registration', 'make_model', 'vehicle_type', 'fuel_type', 'capacity', 'odometer_km', 'driver_name', 'driver_phone',
                  'driver_licence_expiry', 'insurance_expiry', 'inspection_expiry', 'used_for_learners', 'earns_income', 'active', 'notes']
        widgets = {f: DateInput() for f in ('driver_licence_expiry', 'insurance_expiry', 'inspection_expiry')}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)

    def clean_registration(self):
        reg = ' '.join(self.cleaned_data['registration'].upper().split())
        clash = Vehicle.objects.filter(registration=reg).exclude(pk=self.instance.pk)
        if clash.exists():
            raise forms.ValidationError('A vehicle with this registration is already registered.')
        return reg


@permission_required('vehicles.view')
def fleet_home(request):
    start, end = _period(request)
    can = request_has_permission(request, 'vehicles.manage')
    vehicles = list(Vehicle.objects.all().order_by('-active', 'registration'))
    costs = list(_costs(start, end))
    incomes = list(_income(start, end))
    by_v = {}
    for e in costs:
        row = by_v.setdefault(e.vehicle_id, {'FUEL': ZERO, 'REPAIR': ZERO, 'OTHER': ZERO})
        key = 'FUEL' if e.vehicle_cost_type == 'FUEL' else ('REPAIR' if e.vehicle_cost_type in ('REPAIR', 'SERVICE', 'TYRES') else 'OTHER')
        row[key] += e.amount
    inc_by = {}
    for i in incomes:
        inc_by[i.vehicle_id] = inc_by.get(i.vehicle_id, ZERO) + i.amount
    rows, t_fuel, t_rep, t_oth, t_inc = [], ZERO, ZERO, ZERO, ZERO
    for v in vehicles:
        c = by_v.get(v.pk, {'FUEL': ZERO, 'REPAIR': ZERO, 'OTHER': ZERO})
        total = c['FUEL'] + c['REPAIR'] + c['OTHER']
        inc = inc_by.get(v.pk, ZERO)
        t_fuel += c['FUEL']; t_rep += c['REPAIR']; t_oth += c['OTHER']; t_inc += inc
        tags = []
        if not v.active:
            tags.append(badge('Inactive'))
        if v.earns_income:
            tags.append(badge('Earns income', 'ok'))
        if v.used_for_learners:
            tags.append(badge('Learners', 'info'))
        if v.expiring():
            tags.append(badge('Papers due', 'warn'))
        rows.append([link(reverse('fleet_vehicle_detail', args=[v.pk]), v.registration), f'{v.get_vehicle_type_display()}{" · " + v.make_model if v.make_model else ""}',
                     (format_html_join(' ', '{}', ((t,) for t in tags)) if tags else '—'), money(c['FUEL']), money(c['REPAIR']), money(c['OTHER']), money(total), money(inc) if v.earns_income else '—',
                     money(inc - total) if v.earns_income else money(-total)])
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="vehicle_costs.csv"'
        w = csv.writer(resp)
        w.writerow(['Registration', 'Type', 'Fuel', 'Repairs and servicing', 'Other costs', 'Total cost', 'Income', 'Net'])
        for v, r in zip(vehicles, rows):
            c = by_v.get(v.pk, {'FUEL': ZERO, 'REPAIR': ZERO, 'OTHER': ZERO})
            tot = c['FUEL'] + c['REPAIR'] + c['OTHER']
            inc = inc_by.get(v.pk, ZERO)
            w.writerow([v.registration, v.get_vehicle_type_display(), c['FUEL'], c['REPAIR'], c['OTHER'], tot, inc, inc - tot])
        return resp
    total_cost = t_fuel + t_rep + t_oth
    kpis = [('Vehicles', len([v for v in vehicles if v.active])), ('Fuel', money(t_fuel)), ('Repairs & servicing', money(t_rep)), ('Other running costs', money(t_oth)),
            ('Total expenditure', money(total_cost), '#dc2626'), ('Vehicle income', money(t_inc), '#15803d')]
    alerts = _alerts([v for v in vehicles if v.active])
    alert_html = ('<div class="alert alert-warning small">' + '<br>'.join(a for a in alerts[:8]) + '</div>') if alerts else ''
    actions = []
    if can:
        actions = [(reverse('fleet_cost_create'), 'Record fuel / repair', 'btn btn-primary btn-sm'), (reverse('fleet_income_create'), 'Record vehicle income', 'btn btn-soft btn-sm'),
                   (reverse('fleet_vehicle_create'), 'Add vehicle', 'btn btn-soft btn-sm')]
    actions.append((f'?export=csv&start={start or ""}&end={end or ""}', 'Export CSV', 'btn btn-soft btn-sm'))
    return page(request, kicker='Expenditure', title='Vehicles', intro='Running costs of every school vehicle (fuel, repairs, servicing, insurance). Vehicles that carry goods or are hired out also record the money they earn.',
                nav=NAV, active='fleet_home', kpis=kpis, actions=actions, extra_html=alert_html + _filter_bar(request, start, end),
                table={'headers': ['Registration', 'Type', 'Status', 'Fuel', 'Repairs & servicing', 'Other costs', 'Total cost', 'Income', 'Net'], 'rows': rows,
                       'numeric': {3, 4, 5, 6, 7, 8}, 'empty': 'No vehicles yet. Use “Add vehicle”, or register vehicles under Transport.'})


@permission_required('vehicles.manage')
def fleet_vehicle_edit(request, pk=None):
    vehicle = get_object_or_404(Vehicle, pk=pk) if pk else None
    form = VehicleForm(request.POST or None, instance=vehicle)
    if request.method == 'POST' and form.is_valid():
        v = form.save()
        AuditEvent.objects.create(user=request.user, action='Saved vehicle', model_name='Vehicle', object_reference=v.registration)
        messages.success(request, f'Vehicle {v.registration} saved.')
        return redirect('fleet_vehicle_detail', pk=v.pk)
    return page(request, kicker='Expenditure', title=f'Edit {vehicle.registration}' if vehicle else 'Add a vehicle', nav=NAV, active='fleet_home',
                intro='Tick “Earns income” if this vehicle also carries goods or is hired out; tick “Carries learners” if it is used for school transport.',
                form=form, form_title='Vehicle details', form_submit='Save vehicle')


@permission_required('vehicles.view')
def fleet_vehicle_detail(request, pk):
    v = get_object_or_404(Vehicle, pk=pk)
    start, end = _period(request)
    can = request_has_permission(request, 'vehicles.manage')
    costs = list(_costs(start, end, v).order_by('-date', '-pk'))
    incomes = list(_income(start, end, v).order_by('-date', '-pk'))
    fuel = sum((e.amount for e in costs if e.vehicle_cost_type == 'FUEL'), ZERO)
    rep = sum((e.amount for e in costs if e.vehicle_cost_type in ('REPAIR', 'SERVICE', 'TYRES')), ZERO)
    total = sum((e.amount for e in costs), ZERO)
    inc = sum((i.amount for i in incomes), ZERO)
    eff = efficiency(costs)
    kpis = [('Fuel', money(fuel)), ('Repairs & servicing', money(rep)), ('Total expenditure', money(total), '#dc2626')]
    if v.earns_income:
        kpis += [('Income earned', money(inc), '#15803d'), ('Net', money(inc - total))]
    if eff:
        km, litres, kmpl = eff
        kpis += [('Fuel economy', f'{kmpl} km/l'), ('Fuel cost per km', money(fuel / km) if km else '—')]
    if v.odometer_km:
        kpis.append(('Odometer', f'{v.odometer_km:,} km'))
    cost_rows = [[e.date.strftime('%d %b %Y'), badge(e.get_vehicle_cost_type_display(), COST_TONE.get(e.vehicle_cost_type, 'muted')), e.description, e.supplier_name or '—',
                  f'{e.litres}' if e.litres else '—', f'{e.odometer_km:,}' if e.odometer_km else '—', money(e.amount)] for e in costs]
    tables = [{'title': 'Fuel, repairs and other costs', 'headers': ['Date', 'Type', 'Details', 'Supplier', 'Litres', 'Odometer', 'Amount'], 'rows': cost_rows,
               'numeric': {4, 5, 6}, 'empty': 'No costs recorded for this period.'}]
    if v.earns_income:
        tables.append({'title': 'Income earned', 'headers': ['Date', 'Type', 'Paid by', 'Details', 'Method', 'Amount'],
                       'rows': [[i.date.strftime('%d %b %Y'), i.get_income_type_display(), i.customer or '—', i.description, i.get_payment_method_display(), money(i.amount)] for i in incomes],
                       'numeric': {5}, 'empty': 'No income recorded for this period.'})
    actions = [(reverse('fleet_home'), 'All vehicles')]
    if can:
        actions = [(f"{reverse('fleet_cost_create')}?vehicle={v.pk}", 'Record fuel / repair', 'btn btn-primary btn-sm')] + \
                  ([(f"{reverse('fleet_income_create')}?vehicle={v.pk}", 'Record income', 'btn btn-soft btn-sm')] if v.earns_income else []) + \
                  [(reverse('fleet_vehicle_edit', args=[v.pk]), 'Edit vehicle', 'btn btn-soft btn-sm')] + actions
    papers = [(label, d) for label, d in (('Insurance', v.insurance_expiry), ('NTSA inspection', v.inspection_expiry), ('Driver licence', v.driver_licence_expiry)) if d]
    side = ('<div class="es-card mb-3"><div class="es-card-head"><h2>Vehicle</h2></div><div class="es-card-body small">'
            f'{escape(v.get_vehicle_type_display())} · {escape(v.get_fuel_type_display())} · {v.capacity} seats<br>'
            f'Driver: {escape(v.driver_name or "—")} {escape(v.driver_phone)}<br>'
            + ''.join(f'{label}: {d:%d %b %Y}<br>' for label, d in papers) + '</div></div>')
    return page(request, kicker='Vehicles', title=v.registration, intro=v.make_model or '', nav=NAV, active='fleet_home', kpis=kpis, tables=tables, actions=actions,
                side_html=mark_safe(side), extra_html=_filter_bar(request, start, end))


# ------------------------------------------------------------------ costs
class VehicleCostForm(forms.ModelForm):
    payment_method = forms.ChoiceField(choices=Expense.PAYMENT_METHOD, initial='CASH', label='Paid from')

    class Meta:
        model = Expense
        fields = ['vehicle', 'date', 'vehicle_cost_type', 'description', 'supplier_name', 'amount', 'litres', 'odometer_km', 'payment_method', 'reference']
        labels = {'vehicle_cost_type': 'What was it for?', 'reference': 'Receipt / invoice / M-Pesa no.', 'description': 'Details'}
        widgets = {'date': DateInput(), 'description': forms.TextInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['vehicle'].queryset = Vehicle.objects.filter(active=True)
        self.fields['vehicle'].required = True
        self.fields['vehicle_cost_type'].required = True
        self.fields['vehicle_cost_type'].choices = [('', '— choose —')] + list(Expense.VEHICLE_COST)
        self.fields['litres'].help_text = 'Fuel only: litres bought. Together with the odometer this gives km per litre.'
        style(self)

    def clean(self):
        data = super().clean()
        v, t = data.get('vehicle'), data.get('vehicle_cost_type')
        if t != 'FUEL' and data.get('litres'):
            self.add_error('litres', 'Litres apply to fuel only.')
        odo = data.get('odometer_km')
        if v and odo:
            last = Expense.objects.filter(vehicle=v, odometer_km__isnull=False).order_by('-odometer_km').values_list('odometer_km', flat=True).first()
            if last and odo < last:
                self.add_error('odometer_km', f'Lower than the last reading recorded for this vehicle ({last:,} km).')
        return data


@permission_required('vehicles.view')
def fleet_costs(request):
    start, end = _period(request)
    vehicle = Vehicle.objects.filter(pk=request.GET.get('vehicle') or 0).first()
    ctype = request.GET.get('type') or ''
    qs = _costs(start, end, vehicle)
    if ctype in dict(Expense.VEHICLE_COST):
        qs = qs.filter(vehicle_cost_type=ctype)
    qs = qs.order_by('-date', '-pk')
    total = qs.aggregate(v=Sum('amount'))['v'] or ZERO
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="vehicle_running_costs.csv"'
        w = csv.writer(resp)
        w.writerow(['Date', 'Vehicle', 'Type', 'Details', 'Supplier', 'Litres', 'Odometer', 'Amount', 'Reference'])
        for e in qs:
            w.writerow([e.date, e.vehicle.registration, e.get_vehicle_cost_type_display(), e.description, e.supplier_name, e.litres or '', e.odometer_km or '', e.amount, e.reference])
        return resp
    opts = '<div><label class="small d-block">Vehicle</label><select name="vehicle" class="form-select form-select-sm"><option value="">All</option>' + ''.join(
        f'<option value="{v.pk}" {"selected" if vehicle and vehicle.pk == v.pk else ""}>{v.registration}</option>' for v in Vehicle.objects.all()) + '</select></div>'
    opts += '<div><label class="small d-block">Type</label><select name="type" class="form-select form-select-sm"><option value="">All</option>' + ''.join(
        f'<option value="{k}" {"selected" if k == ctype else ""}>{lab}</option>' for k, lab in Expense.VEHICLE_COST) + '</select></div>'
    rows = [[e.date.strftime('%d %b %Y'), link(reverse('fleet_vehicle_detail', args=[e.vehicle_id]), e.vehicle.registration), badge(e.get_vehicle_cost_type_display(), COST_TONE.get(e.vehicle_cost_type, 'muted')),
             e.description, e.supplier_name or '—', f'{e.litres}' if e.litres else '—', money(e.amount)] for e in qs[:500]]
    actions = [(f'?export=csv&start={start or ""}&end={end or ""}&vehicle={vehicle.pk if vehicle else ""}&type={ctype}', 'Export CSV', 'btn btn-soft btn-sm')]
    if request_has_permission(request, 'vehicles.manage'):
        actions.insert(0, (reverse('fleet_cost_create'), 'Record fuel / repair', 'btn btn-primary btn-sm'))
    return page(request, kicker='Expenditure', title='Fuel, repairs and vehicle costs', nav=NAV, active='fleet_costs', kpis=[('Entries', qs.count()), ('Total', money(total), '#dc2626')],
                actions=actions, extra_html=_filter_bar(request, start, end, opts),
                table={'headers': ['Date', 'Vehicle', 'Type', 'Details', 'Supplier', 'Litres', 'Amount'], 'rows': rows, 'numeric': {5, 6}, 'empty': 'No vehicle costs recorded.'})


@permission_required('vehicles.manage')
def fleet_cost_create(request):
    initial = {'date': timezone.localdate()}
    if request.GET.get('vehicle'):
        initial['vehicle'] = request.GET.get('vehicle')
    form = VehicleCostForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        e = form.save(commit=False)
        e.category = f'Vehicle {e.get_vehicle_cost_type_display().lower()}'
        e.recorded_by = request.user
        e.save()
        post_expense(e, request.user)
        if e.odometer_km and (not e.vehicle.odometer_km or e.odometer_km > e.vehicle.odometer_km):
            e.vehicle.odometer_km = e.odometer_km
            e.vehicle.save(update_fields=['odometer_km', 'updated_at'])
        AuditEvent.objects.create(user=request.user, action='RECORD_EXPENSE', model_name='Expense', object_reference=str(e.pk),
                                  details=f'{e.vehicle.registration} {e.get_vehicle_cost_type_display()}: KSh {e.amount:.2f}; {e.description}')
        messages.success(request, f'{e.get_vehicle_cost_type_display()} of KSh {e.amount:,.2f} recorded for {e.vehicle.registration}.')
        return redirect('fleet_vehicle_detail', pk=e.vehicle_id)
    return page(request, kicker='Expenditure', title='Record fuel, repair or other vehicle cost', nav=NAV, active='fleet_costs',
                intro='Saved as an expense against the vehicle and posted to the ledger (fuel, repairs and maintenance, insurance and licences each have their own account).',
                form=form, form_title='Vehicle cost', form_submit='Save cost')


# ------------------------------------------------------------------ income
class VehicleIncomeForm(forms.ModelForm):
    class Meta:
        model = VehicleIncome
        fields = ['vehicle', 'date', 'income_type', 'customer', 'description', 'amount', 'payment_method', 'reference', 'distance_km']
        labels = {'reference': 'M-Pesa code / receipt no.'}
        widgets = {'date': DateInput(), 'description': forms.TextInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['vehicle'].queryset = Vehicle.objects.filter(active=True, earns_income=True)
        style(self)


@permission_required('vehicles.view')
def fleet_income_list(request):
    start, end = _period(request)
    qs = _income(start, end).order_by('-date', '-pk')
    total = qs.aggregate(v=Sum('amount'))['v'] or ZERO
    by_type = {label: qs.filter(income_type=k).aggregate(v=Sum('amount'))['v'] or ZERO for k, label in VehicleIncome.INCOME_TYPE}
    rows = [[i.date.strftime('%d %b %Y'), link(reverse('fleet_vehicle_detail', args=[i.vehicle_id]), i.vehicle.registration), i.get_income_type_display(), i.customer or '—',
             i.description, i.get_payment_method_display(), i.reference or '—', money(i.amount)] for i in qs[:500]]
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="vehicle_income.csv"'
        w = csv.writer(resp)
        w.writerow(['Date', 'Vehicle', 'Type', 'Paid by', 'Details', 'Method', 'Reference', 'Amount'])
        for i in qs:
            w.writerow([i.date, i.vehicle.registration, i.get_income_type_display(), i.customer, i.description, i.get_payment_method_display(), i.reference, i.amount])
        return resp
    kpis = [('Total income', money(total), '#15803d')] + [(k, money(v)) for k, v in by_type.items() if v]
    actions = [(f'?export=csv&start={start or ""}&end={end or ""}', 'Export CSV', 'btn btn-soft btn-sm')]
    if request_has_permission(request, 'vehicles.manage'):
        actions.insert(0, (reverse('fleet_income_create'), 'Record vehicle income', 'btn btn-primary btn-sm'))
    return page(request, kicker='Vehicles', title='Vehicle income', intro='Payments received for goods carried, hire and charter work by vehicles marked “Earns income”.', nav=NAV, active='fleet_income_list',
                kpis=kpis, actions=actions, extra_html=_filter_bar(request, start, end),
                table={'headers': ['Date', 'Vehicle', 'Type', 'Paid by', 'Details', 'Method', 'Reference', 'Amount'], 'rows': rows, 'numeric': {7}, 'empty': 'No vehicle income recorded.'})


@permission_required('vehicles.manage')
def fleet_income_create(request):
    initial = {'date': timezone.localdate()}
    if request.GET.get('vehicle'):
        initial['vehicle'] = request.GET.get('vehicle')
    form = VehicleIncomeForm(request.POST or None, initial=initial)
    if not form.fields['vehicle'].queryset.exists():
        messages.info(request, 'No vehicle is marked “Earns income” yet. Add a vehicle (or edit one) and tick “Earns income”.')
        return redirect('fleet_home')
    if request.method == 'POST' and form.is_valid():
        i = form.save(commit=False)
        i.recorded_by = request.user
        i.save()
        post_vehicle_income(i, request.user)
        AuditEvent.objects.create(user=request.user, action='RECORD_VEHICLE_INCOME', model_name='VehicleIncome', object_reference=str(i.pk),
                                  details=f'{i.vehicle.registration} {i.get_income_type_display()}: KSh {i.amount:.2f}')
        messages.success(request, f'Income of KSh {i.amount:,.2f} recorded for {i.vehicle.registration}.')
        return redirect('fleet_vehicle_detail', pk=i.vehicle_id)
    return page(request, kicker='Vehicles', title='Record vehicle income', nav=NAV, active='fleet_income_list',
                intro='Money received for goods carried, hire or charter work. Posted to the ledger as vehicle hire and transport income.',
                form=form, form_title='Income received', form_submit='Save income')
