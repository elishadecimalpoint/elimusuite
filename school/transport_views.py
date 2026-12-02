from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Sum, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import (
    TransportRoute, StudentTransportAssignment, TransportRouteRate,
    TransportInvoice, TransportPayment, SchoolProfile, Student,
)
from .transport_forms import (
    TransportRouteForm, TransportAssignmentForm, TransportRouteRateForm,
    TransportInvoiceGenerationForm, TransportPaymentForm,
)


def _require_transport(request, manage=False):
    if request.user.is_superuser:
        return True
    perms = getattr(request, 'school_permissions', set())
    required = 'transport.manage' if manage else 'transport.view'
    return required in perms


def transport_home(request):
    if not _require_transport(request):
        return HttpResponseForbidden('Transport billing is available to the Bursar, Principal and platform super administrator.')
    routes = TransportRoute.objects.filter(active=True).count()
    assignments = StudentTransportAssignment.objects.filter(status='ACTIVE').count()
    invoices = TransportInvoice.objects.exclude(status='CANCELLED')
    billed = invoices.aggregate(total=Sum('amount_due'))['total'] or Decimal('0.00')
    paid = TransportPayment.objects.filter(status='ACTIVE', invoice__status__in=['OPEN', 'PART_PAID', 'PAID']).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    open_invoices = invoices.exclude(status='PAID').count()
    recent = invoices.select_related('student', 'route_rate__route', 'term', 'academic_year').order_by('-issued_on', '-pk')[:10]
    return render(request, 'school/transport_home.html', {
        'route_count': routes, 'assignment_count': assignments, 'billed_total': billed,
        'paid_total': paid, 'outstanding_total': billed - paid, 'open_invoice_count': open_invoices,
        'recent_invoices': recent, 'can_manage_transport': _require_transport(request, manage=True),
    })


@login_required
def transport_routes(request):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can create or change routes.')
    form = TransportRouteForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        route = form.save()
        messages.success(request, f'Route {route.code} — {route.name} was saved. Add a charge rate for each academic term.')
        return redirect('transport_routes')
    routes = TransportRoute.objects.order_by('name')
    return render(request, 'school/transport_routes.html', {'form': form, 'routes': routes})


@login_required
def transport_route_edit(request, pk):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can change routes.')
    route = get_object_or_404(TransportRoute, pk=pk)
    form = TransportRouteForm(request.POST or None, instance=route)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Transport route updated.')
        return redirect('transport_routes')
    return render(request, 'school/transport_route_edit.html', {'form': form, 'route': route})


@login_required
def transport_rates(request):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can define route charges.')
    form = TransportRouteRateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        rate = form.save()
        messages.success(request, f'Charge of KSh {rate.amount} saved for {rate.route.name} — {rate.term}.')
        return redirect('transport_rates')
    rates = TransportRouteRate.objects.select_related('route', 'academic_year', 'term').order_by('-academic_year__start_date', '-term__start_date', 'route__name')
    return render(request, 'school/transport_rates.html', {'form': form, 'rates': rates})


@login_required
def transport_rate_edit(request, pk):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can change route charges.')
    rate = get_object_or_404(TransportRouteRate, pk=pk)
    form = TransportRouteRateForm(request.POST or None, instance=rate)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Transport charge rate updated. Existing invoices keep their original billed amount.')
        return redirect('transport_rates')
    return render(request, 'school/transport_rate_edit.html', {'form': form, 'rate': rate})


@login_required
def transport_assignments(request):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can assign students to routes.')
    form = TransportAssignmentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        assignment = form.save()
        messages.success(request, f'{assignment.student.full_name} was assigned to {assignment.route.name}.')
        return redirect('transport_assignments')
    assignments = StudentTransportAssignment.objects.select_related('student', 'route', 'academic_year').order_by('route__name', 'student__last_name')
    return render(request, 'school/transport_assignments.html', {'form': form, 'assignments': assignments})


@login_required
def transport_generate_invoices(request):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can generate bills.')
    form = TransportInvoiceGenerationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        year = form.cleaned_data['academic_year']
        term = form.cleaned_data['term']
        route = form.cleaned_data['route']
        from .transport_fares import resolve_fare
        routes = TransportRoute.objects.filter(active=True)
        if route:
            routes = routes.filter(pk=route.pk)
        created = 0
        skipped_existing = 0
        no_assignments = 0
        missing_fare = []
        with transaction.atomic():
            assignments = StudentTransportAssignment.objects.filter(
                route__in=routes, academic_year=year, status='ACTIVE', start_date__lte=term.end_date,
            ).filter(Q(end_date__isnull=True) | Q(end_date__gte=term.start_date)).select_related('student', 'route', 'pickup_stop')
            for assignment in assignments:
                if TransportInvoice.objects.filter(student=assignment.student, term=term).exists():
                    skipped_existing += 1
                    continue
                invoice_number = f'TRN-{year.name}-{term.pk}-{assignment.student.admission_number}'[:60]
                if TransportInvoice.objects.filter(invoice_number=invoice_number).exists():
                    skipped_existing += 1
                    continue
                amount, fare, rate, source = resolve_fare(assignment, year, term)
                if amount is None:
                    missing_fare.append(f'{assignment.student.full_name} ({source})')
                    continue
                TransportInvoice.objects.create(
                    school_id=request.current_school.pk, invoice_number=invoice_number, student=assignment.student,
                    academic_year=year, term=term, assignment=assignment, route_rate=rate, fare=fare, amount_due=amount,
                    issued_on=timezone.localdate(), due_date=(fare.due_date if fare and fare.due_date else (rate.due_date if rate else None)),
                    status='OPEN',
                )
                created += 1
            if created == 0:
                no_assignments = 1
        if missing_fare:
            messages.warning(request, f'{len(missing_fare)} learner(s) not billed because no fare applies: ' + '; '.join(missing_fare[:8]) + ('…' if len(missing_fare) > 8 else '') + '. Set fares under Transport → Routes & fares.')
        if created:
            messages.success(request, f'Generated {created} separate transport invoice(s) for {term}. No tuition/fee charges were changed.')
        elif skipped_existing:
            messages.info(request, f'No new invoices were generated; {skipped_existing} existing student-term invoice(s) were skipped to prevent duplicate billing.')
        elif no_assignments:
            messages.warning(request, 'No eligible students had an active route assignment and matching active route rate for this term.')
        return redirect('transport_invoices')
    return render(request, 'school/transport_generate_invoices.html', {'form': form})


@login_required
def transport_invoices(request):
    if not _require_transport(request):
        return HttpResponseForbidden('Transport billing is available to the Bursar, Principal and platform super administrator.')
    invoices = TransportInvoice.objects.select_related('student', 'route_rate__route', 'academic_year', 'term').order_by('-issued_on', 'student__last_name')
    status = request.GET.get('status', '').strip()
    if status in dict(TransportInvoice.STATUS):
        invoices = invoices.filter(status=status)
    query = request.GET.get('q', '').strip()
    if query:
        invoices = invoices.filter(Q(student__admission_number__icontains=query) | Q(student__first_name__icontains=query) | Q(student__last_name__icontains=query) | Q(invoice_number__icontains=query))
    return render(request, 'school/transport_invoices.html', {'invoices': invoices, 'status_filter': status, 'statuses': TransportInvoice.STATUS, 'query': query, 'can_manage_transport': _require_transport(request, manage=True)})


@login_required
def transport_invoice_detail(request, pk):
    if not _require_transport(request):
        return HttpResponseForbidden('Transport billing is available to the Bursar, Principal and platform super administrator.')
    invoice = get_object_or_404(TransportInvoice.objects.select_related('student', 'route_rate__route', 'academic_year', 'term'), pk=pk)
    payment_form = TransportPaymentForm() if _require_transport(request, manage=True) else None
    if request.method == 'POST':
        if not _require_transport(request, manage=True):
            return HttpResponseForbidden('Only an authorized transport billing user can record transport payments.')
        payment_form = TransportPaymentForm(request.POST)
        payment_form.instance.invoice = invoice
        if payment_form.is_valid():
            with transaction.atomic():
                payment = payment_form.save(commit=False)
                payment.invoice = invoice
                payment.received_by = request.user
                payment.receipt_number = f'TRP-{request.current_school.pk}-{timezone.now().strftime("%Y%m%d%H%M%S%f")}'[:60]
                payment.school_id = request.current_school.pk
                payment.save()
            messages.success(request, f'Transport payment recorded. Receipt {payment.receipt_number}.')
            return redirect('transport_invoice_detail', pk=invoice.pk)
    payments = invoice.payments.select_related('received_by').order_by('-payment_date', '-pk')
    return render(request, 'school/transport_invoice_detail.html', {
        'invoice': invoice, 'payments': payments, 'payment_form': payment_form,
        'can_manage_transport': _require_transport(request, manage=True),
    })


@login_required
@require_POST
def transport_payment_reverse(request, pk):
    if not _require_transport(request, manage=True):
        return HttpResponseForbidden('Only an authorized transport billing user can reverse a transport payment.')
    payment = get_object_or_404(TransportPayment, pk=pk)
    reason = request.POST.get('reason', '').strip()
    if len(reason) < 5:
        messages.error(request, 'Enter a reversal reason of at least five characters.')
        return redirect('transport_invoice_detail', pk=payment.invoice_id)
    payment.status = 'REVERSED'
    payment.reversed_by = request.user
    payment.reversed_at = timezone.now()
    payment.reversal_reason = reason
    payment.save(update_fields=['status', 'reversed_by', 'reversed_at', 'reversal_reason', 'updated_at'])
    payment.invoice.refresh_status()
    messages.success(request, 'Transport payment reversed. The transport invoice balance has been recalculated.')
    return redirect('transport_invoice_detail', pk=payment.invoice_id)
