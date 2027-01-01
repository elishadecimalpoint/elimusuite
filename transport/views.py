import re
from math import asin, cos, radians, sin, sqrt
from io import BytesIO

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from school.access_control import permission_required, request_has_permission
from school.models import TransportStop, TransportRoute, Vehicle, StudentTransportAssignment, Student, Term
from . import services


def _code(name):
    base = re.sub(r'[^A-Z0-9]', '', name.upper())[:8] or 'R'
    code, i = base, 1
    while TransportRoute.objects.filter(code=code).exists():
        i += 1
        code = f'{base}{i}'
    return code


@permission_required('transport.view')
def routes(request):
    can_manage = request_has_permission(request, 'transport.manage')
    term = services.current_term()
    edit = TransportRoute.objects.filter(pk=request.GET.get('edit') or 0).first()
    if request.method == 'POST' and can_manage:
        if request.POST.get('action') in ('stop', 'assign', 'locate'):
            return _stop_action(request)
        r = TransportRoute.objects.filter(pk=request.POST.get('pk') or 0).first()
        name = (request.POST.get('name') or '').strip()[:120]
        try:
            charge = round(float(request.POST.get('one_way_charge') or ''), 2)
            assert charge >= 0
        except (ValueError, AssertionError):
            charge = None
        if not name or charge is None:
            messages.error(request, 'Enter the route name and the one-way charge.')
            return redirect('tr_routes')
        r = r or TransportRoute(code=_code(name))
        r.name, r.one_way_charge = name, charge
        r.pickup_points = (request.POST.get('pickup_points') or '').strip()
        r.vehicle = Vehicle.objects.filter(pk=request.POST.get('vehicle') or 0).first()
        r.active = request.POST.get('active') != '0'
        r.save()
        messages.success(request, f'{r.name} saved: KES {r.one_way_charge:,.2f} one way' + (f' → KES {services.term_charge(r, term):,.2f} for {term.name} ({services.formula(r, term)})' if term else '') + '.')
        return redirect('tr_routes')
    terms = list(Term.objects.select_related('academic_year').order_by('-start_date')[:3])
    # Between school years there is no current term: show the latest one.
    term = Term.objects.filter(pk=request.GET.get('term') or 0).first() or term or (terms[0] if terms else None)
    rows = []
    for r in TransportRoute.objects.annotate(n=Count('assignments', filter=Q(assignments__status='ACTIVE'))).select_related('vehicle'):
        seats = r.vehicle.capacity if r.vehicle else None
        rows.append({'r': r, 'n': r.n, 'term_charge': services.term_charge(r, term) if term else None, 'seats': seats,
                     'free': max(seats - r.n, 0) if seats is not None else None, 'percent': min(round(100 * r.n / seats), 100) if seats else 0})
    selected = next((x for x in rows if str(x['r'].pk) == request.GET.get('route')), rows[0] if rows else None)

    school = request.current_school
    riders = list(StudentTransportAssignment.objects.filter(status='ACTIVE')
                  .select_related('student__class_level', 'student__stream', 'route', 'pickup_stop')
                  .order_by('student__first_name', 'student__last_name'))
    stops_by_route = {}
    for st in TransportStop.objects.filter(active=True).order_by('order', 'name'):
        stops_by_route.setdefault(st.route_id, []).append(st)

    stops, no_stop = [], []
    if selected:
        route_riders = [a for a in riders if a.route_id == selected['r'].pk]
        stops = [{'stop': st, 'riders': [a for a in route_riders if a.pickup_stop_id == st.pk]} for st in stops_by_route.get(selected['r'].pk, [])]
        no_stop = [a for a in route_riders if not a.pickup_stop_id]

    costs = []
    for a in riders:
        amount = services.term_charge(a.route, term, a.trip_type) if term else None
        km = _km_a_day(a, stops_by_route.get(a.route_id, []), school)
        costs.append({'a': a, 'amount': amount, 'km': km})
    summary = []
    for x in rows:
        mine = [c for c in costs if c['a'].route_id == x['r'].pk]
        total = sum((c['amount'] or 0) for c in mine)
        summary.append({'r': x['r'], 'n': len(mine), 'day': x['r'].one_way_charge * 2 if x['r'].one_way_charge is not None else None,
                        'total': total, 'average': total / len(mine) if mine else None})
    grand = sum(x['total'] for x in summary)

    q = (request.GET.get('q') or '').strip()
    if q:
        costs = [c for c in costs if q.lower() in f"{c['a'].student.full_name} {c['a'].student.admission_number}".lower()]

    def point(lat, lng):
        return [float(lat), float(lng)] if lat is not None and lng is not None else None
    map_data = {'school': point(school.latitude, school.longitude),
                'stops': [{'id': s['stop'].pk, 'name': s['stop'].name, 'at': point(s['stop'].latitude, s['stop'].longitude)} for s in stops]}
    stats = [('Learners riding', len(riders)), ('Routes', sum(1 for x in rows if x['r'].active)),
             ('Free seats', sum(x['free'] or 0 for x in rows if x['r'].active)), ('Without a stop', sum(1 for a in riders if not a.pickup_stop_id))]
    return render(request, 'transport/routes.html', {
        'rows': rows, 'selected': selected, 'stops': stops, 'no_stop': no_stop, 'stats': stats, 'map_data': map_data,
        'summary': summary, 'grand': grand, 'grand_average': grand / len(riders) if riders else None, 'riders_total': len(riders),
        'page': Paginator(costs, 10).get_page(request.GET.get('page')), 'q': q, 'term': term, 'terms': sorted(terms, key=lambda t: t.start_date),
        'days': services.term_days(term) if term else None, 'edit': edit, 'vehicles': Vehicle.objects.filter(active=True), 'can_manage': can_manage})


def _km_a_day(assignment, stops, school):
    """Straight-line distance from the learner's stop to school through the later stops, counted once per trip they ride."""
    ids = [s.pk for s in stops]
    if assignment.pickup_stop_id not in ids:
        return None
    path = [(s.latitude, s.longitude) for s in stops[ids.index(assignment.pickup_stop_id):]] + [(school.latitude, school.longitude)]
    path = [(radians(float(a)), radians(float(b))) for a, b in path if a is not None and b is not None]
    if stops[ids.index(assignment.pickup_stop_id)].latitude is None or school.latitude is None:
        return None
    km = sum(6371 * 2 * asin(sqrt(sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2)) for (a, b), (c, d) in zip(path, path[1:]))
    return round(km * services.TRIPS.get(assignment.trip_type, 2), 1)


def _stop_action(request):
    """Add a stop, say where a learner gets on, or put the school or a stop on the map."""
    action = request.POST.get('action')
    route = TransportRoute.objects.filter(pk=request.POST.get('route') or 0).first()
    back = redirect(request.path + (f'?route={route.pk}' if route else ''))
    if action == 'stop':
        name = (request.POST.get('name') or '').strip()[:120]
        if route and name:
            last = TransportStop.objects.filter(route=route).order_by('-order').first()
            _, created = TransportStop.objects.get_or_create(route=route, name=name, defaults={'order': (last.order if last else 0) + 1})
            messages.success(request, f'{name} added to {route.name}.' if created else f'{name} is already on {route.name}.')
    elif action == 'assign':
        a = StudentTransportAssignment.objects.filter(pk=request.POST.get('assignment') or 0, status='ACTIVE').select_related('student').first()
        stop = TransportStop.objects.filter(pk=request.POST.get('stop') or 0).first()
        if a and stop and stop.route_id == a.route_id:
            a.pickup_stop = stop
            a.save()
            messages.success(request, f'{a.student.first_name} gets on at {stop.name}.')
    else:
        try:
            lat, lng = round(float(request.POST['lat']), 6), round(float(request.POST['lng']), 6)
            assert -90 <= lat <= 90 and -180 <= lng <= 180
        except (KeyError, ValueError, AssertionError):
            messages.error(request, 'Choose a place on the map.')
            return back
        if request.POST.get('target') == 'school':
            place = request.current_school
        else:
            place = TransportStop.objects.filter(pk=request.POST.get('target') or 0).first()
        if place:
            place.latitude, place.longitude = lat, lng
            place.save(update_fields=['latitude', 'longitude'])
            messages.success(request, 'Saved on the map.')
    return back


@permission_required('transport.view')
def learners(request):
    can_manage = request_has_permission(request, 'transport.manage')
    term = Term.objects.filter(pk=request.GET.get('term') or 0).first() or services.current_term()
    if request.method == 'POST' and can_manage:
        if request.POST.get('action') == 'bill':
            return _bill(request)
        q = (request.POST.get('admission') or '').strip()
        s = Student.objects.filter(admission_number__iexact=q).first()
        route = TransportRoute.objects.filter(pk=request.POST.get('route') or 0).first()
        if request.POST.get('action') == 'remove':
            s = Student.objects.filter(pk=request.POST.get('student') or 0).first()
            route = None
        if not s:
            messages.error(request, f'No learner with admission number "{q}".')
        else:
            msg = services.set_student_transport(s, route, request.POST.get('trip') or 'TWO_WAY', request.user)
            if msg:
                messages.success(request, msg)
        return redirect(request.get_full_path())
    qs = StudentTransportAssignment.objects.filter(status='ACTIVE').select_related('student__class_level', 'student__stream', 'route').order_by('route__name', 'student__last_name')
    rid = request.GET.get('route', '')
    if rid.isdigit():
        qs = qs.filter(route_id=int(rid))
    rows = []
    for a in qs:
        ch = services.transport_charge(a.student, term) if term else None
        rows.append({'a': a, 'due': services.term_charge(a.route, term, a.trip_type) if term else None, 'charge': ch})
    if request.GET.get('format') == 'excel':
        return _excel(rows, term)
    return render(request, 'transport/learners.html', {'rows': rows, 'term': term, 'routes': TransportRoute.objects.filter(active=True), 'route_id': rid,
                                                       'can_manage': can_manage, 'terms': Term.objects.select_related('academic_year').order_by('-start_date')[:9],
                                                       'unbilled': sum(1 for r in rows if r['due'] is not None and not r['charge'])})


def _bill(request):
    term = Term.objects.filter(pk=request.POST.get('term') or 0).first()
    if not term:
        messages.error(request, 'Choose the term to bill.')
        return redirect('tr_learners')
    made, skipped, notes = services.bill_term(term, request.user)
    messages.success(request, f'{term}: transport charges added to {made} learner fee account(s); {skipped} were already billed or skipped.')
    for n in notes:
        messages.warning(request, n)
    return redirect(f'/transport/riders/?term={term.pk}')


def _excel(rows, term):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Transport learners'
    ws.append([f'Learners on school transport — {term}' if term else 'Learners on school transport'])
    ws['A1'].font = Font(bold=True, size=12)
    ws.append(['Route', 'Adm no.', 'Learner', 'Class', 'Trip', 'One way (KES)', 'Term charge (KES)', 'Billed'])
    for c in ws[2]:
        c.font = Font(bold=True)
    for r in rows:
        a = r['a']
        ws.append([a.route.name, a.student.admission_number, a.student.full_name, str(a.student.stream or a.student.class_level), a.get_trip_type_display(),
                   float(a.route.one_way_charge or 0), float(r['due'] or 0), 'Yes' if r['charge'] else 'No'])
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = 'attachment; filename="transport-learners.xlsx"'
    return resp
