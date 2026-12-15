"""Transport set-up: route registration, vehicles, fares grid and route manifests."""
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .access_control import permission_required, request_has_permission
from .models import (
    TransportRoute, TransportStop, TransportFare, Vehicle, StudentTransportAssignment, Term, AcademicYear, AuditEvent,
)
from .transport_forms import TransportRouteForm

TRIPS = StudentTransportAssignment.TRIP


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ['registration', 'make_model', 'vehicle_type', 'fuel_type', 'capacity', 'driver_name', 'driver_phone', 'driver_licence_expiry',
                  'conductor_name', 'insurance_expiry', 'inspection_expiry', 'used_for_learners', 'earns_income', 'active']
        widgets = {f: forms.DateInput(attrs={'type': 'date'}) for f in ('driver_licence_expiry', 'insurance_expiry', 'inspection_expiry')}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            f.widget.attrs.setdefault('class', 'form-check-input' if isinstance(f.widget, forms.CheckboxInput) else 'form-control')

    def clean_registration(self):
        return self.cleaned_data['registration'].upper().replace(' ', ' ').strip()


def _current_term():
    today = timezone.localdate()
    return (Term.objects.filter(start_date__lte=today, end_date__gte=today).first() or Term.objects.filter(is_current=True).first()
            or Term.objects.order_by('-start_date').first())


@permission_required('transport.view')
def transport_setup(request):
    """Register routes and see each route's vehicle, stops, learners and fare status at a glance."""
    can_manage = request_has_permission(request, 'transport.manage')
    form = TransportRouteForm(request.POST or None)
    if request.method == 'POST' and can_manage and form.is_valid():
        route = form.save()
        AuditEvent.objects.create(user=request.user, action='Registered transport route', model_name='TransportRoute', object_reference=route.code)
        messages.success(request, f'Route {route.code} registered. Now add pickup points and set fares.')
        return redirect('transport_route_fares', pk=route.pk)
    term = _current_term()
    routes = (TransportRoute.objects.select_related('vehicle')
              .annotate(n_stops=Count('stops', filter=Q(stops__active=True), distinct=True),
                        n_learners=Count('assignments', filter=Q(assignments__status='ACTIVE'), distinct=True),
                        n_fares=Count('fares', filter=Q(fares__term=term), distinct=True) if term else Count('fares')))
    vehicles = Vehicle.objects.filter(active=True)
    alerts = [(v, v.expiring()) for v in vehicles if v.expiring()]
    return render(request, 'school/transport_setup.html', {'routes': routes, 'form': form, 'can_manage': can_manage, 'term': term,
                                                            'alerts': alerts, 'over_capacity': [r for r in routes if r.vehicle and r.n_learners > r.vehicle.capacity]})


@permission_required('transport.view')
def transport_vehicles(request, pk=None):
    can_manage = request_has_permission(request, 'transport.manage')
    vehicle = get_object_or_404(Vehicle, pk=pk) if pk else None
    form = VehicleForm(request.POST or None, instance=vehicle)
    if request.method == 'POST' and can_manage and form.is_valid():
        form.save()
        messages.success(request, 'Vehicle saved.')
        return redirect('transport_vehicles')
    vehicles = Vehicle.objects.annotate(n_routes=Count('routes'))
    return render(request, 'school/transport_vehicles.html', {'vehicles': vehicles, 'form': form, 'editing': vehicle, 'can_manage': can_manage,
                                                               'today': timezone.localdate(), 'soon': timezone.localdate() + timezone.timedelta(days=30)})


@permission_required('transport.view')
def transport_route_fares(request, pk):
    """Fare grid: rows = whole route + each pickup point; columns = trip types; one term at a time."""
    route = get_object_or_404(TransportRoute.objects.select_related('vehicle'), pk=pk)
    can_manage = request_has_permission(request, 'transport.manage')
    terms = Term.objects.select_related('academic_year').order_by('-start_date')
    term = terms.filter(pk=request.GET.get('term') or request.POST.get('term') or 0).first() or _current_term()
    stops = list(route.stops.filter(active=True))
    if request.method == 'POST' and can_manage:
        action = request.POST.get('action')
        if action == 'add_stop':
            name = request.POST.get('stop_name', '').strip()[:120]
            if name:
                order = (max([s.order for s in stops]) + 1) if stops else 1
                TransportStop.objects.get_or_create(route=route, name=name, defaults={'order': order})
                messages.success(request, f'Pickup point "{name}" added.')
            return redirect(f'/transport/routes/{route.pk}/fares/?term={term.pk if term else ""}')
        if action == 'save_fares' and term:
            errors = changed = 0
            due = request.POST.get('due_date') or None
            with transaction.atomic():
                for stop in [None] + stops:
                    for trip, _label in TRIPS:
                        key = f'fare_{stop.pk if stop else 0}_{trip}'
                        raw = (request.POST.get(key) or '').replace(',', '').strip()
                        existing = TransportFare.objects.filter(route=route, stop=stop, term=term, trip_type=trip).first()
                        if raw == '':
                            if existing and not existing.invoices.exists():
                                existing.delete()
                                changed += 1
                            continue
                        try:
                            amount = Decimal(raw)
                            if amount <= 0:
                                raise InvalidOperation
                        except InvalidOperation:
                            errors += 1
                            continue
                        fare = existing or TransportFare(route=route, stop=stop, term=term, academic_year=term.academic_year, trip_type=trip)
                        if fare.amount != amount or (due and str(fare.due_date) != due):
                            fare.amount = amount
                            if due:
                                fare.due_date = due
                            fare.save()
                            changed += 1
            AuditEvent.objects.create(user=request.user, action='Updated transport fares', model_name='TransportFare',
                                      object_reference=route.code, details=f'{term}: {changed} change(s)')
            messages.success(request, f'Fares saved for {term} ({changed} change(s)).' + (f' {errors} value(s) ignored — use amounts above zero.' if errors else ''))
            return redirect(f'/transport/routes/{route.pk}/fares/?term={term.pk}')
        if action == 'copy' and term:
            source = Term.objects.filter(pk=request.POST.get('from_term') or 0).first()
            copied = 0
            if source:
                for f in TransportFare.objects.filter(route=route, term=source):
                    if not TransportFare.objects.filter(route=route, stop=f.stop, term=term, trip_type=f.trip_type).exists():
                        TransportFare.objects.create(route=route, stop=f.stop, term=term, academic_year=term.academic_year,
                                                     trip_type=f.trip_type, amount=f.amount)
                        copied += 1
            messages.success(request, f'Copied {copied} fare(s) from {source}.' if source else 'Choose a term to copy from.')
            return redirect(f'/transport/routes/{route.pk}/fares/?term={term.pk}')
    fares = {(f.stop_id or 0, f.trip_type): f for f in TransportFare.objects.filter(route=route, term=term)} if term else {}
    rows = []
    for stop in [None] + stops:
        sid = stop.pk if stop else 0
        rows.append({'stop': stop, 'sid': sid, 'cells': [{'trip': t, 'fare': fares.get((sid, t))} for t, _l in TRIPS],
                     'learners': stop.assignments.filter(status='ACTIVE').count() if stop else None})
    any_due = next((f.due_date for f in fares.values() if f.due_date), None)
    return render(request, 'school/transport_route_fares.html', {'route': route, 'terms': terms, 'term': term, 'rows': rows, 'trips': TRIPS,
                                                                  'can_manage': can_manage, 'due_date': any_due})


@permission_required('transport.view')
def transport_manifest(request):
    """Printable list of learners per route and pickup point with parent phone numbers."""
    routes = TransportRoute.objects.filter(active=True).select_related('vehicle')
    route = routes.filter(pk=request.GET.get('route') or 0).first()
    selected = [route] if route else list(routes)
    trip = request.GET.get('trip', '')
    sheets = []
    for r in selected:
        qs = (StudentTransportAssignment.objects.filter(route=r, status='ACTIVE')
              .select_related('student__class_level', 'student__stream', 'pickup_stop').prefetch_related('student__guardians'))
        if trip == 'MORNING':
            qs = qs.filter(trip_type__in=['TWO_WAY', 'MORNING'])
        elif trip == 'EVENING':
            qs = qs.filter(trip_type__in=['TWO_WAY', 'EVENING'])
        groups = {}
        for a in qs.order_by('pickup_stop__order', 'student__last_name'):
            groups.setdefault(a.pickup_stop.name if a.pickup_stop else 'No pickup point set', []).append(a)
        sheets.append({'route': r, 'groups': groups, 'count': qs.count()})
    return render(request, 'school/transport_manifest.html', {'routes': routes, 'route': route, 'sheets': sheets, 'trip': trip,
                                                               'trips': TRIPS, 'today': timezone.localdate()})
