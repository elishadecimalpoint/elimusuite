import re
from io import BytesIO

from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from school.access_control import permission_required, request_has_permission
from school.models import TransportRoute, Vehicle, StudentTransportAssignment, Student, Term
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
    rows = []
    for r in TransportRoute.objects.annotate(n=Count('assignments', filter=Q(assignments__status='ACTIVE'))).select_related('vehicle'):
        rows.append({'r': r, 'n': r.n, 'term_charge': services.term_charge(r, term) if term else None})
    return render(request, 'transport/routes.html', {'rows': rows, 'term': term, 'days': services.term_days(term) if term else None, 'edit': edit,
                                                     'vehicles': Vehicle.objects.filter(active=True), 'can_manage': can_manage,
                                                     'terms': Term.objects.select_related('academic_year').order_by('-start_date')[:9]})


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
