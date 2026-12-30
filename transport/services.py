"""School transport charges: one-way charge × 2 trips × (term days − 1), posted to the learner's fee account."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from school.models import FeeItem, FeeCharge, PaymentAllocation, StudentTransportAssignment, Term, AcademicYear

FEE_ITEM = 'Transport'
TRIPS = {'TWO_WAY': 2, 'MORNING': 1, 'EVENING': 1}


def half_term_days(term):
    """Calendar days of the optional half-term, first and last day included."""
    if not (term.half_term_start and term.half_term_end):
        return 0
    return max((term.half_term_end - term.half_term_start).days + 1, 0)


def term_days(term):
    """Days from the term dates, less one day (e.g. 6 Jan → 4 Apr = 89), less any half-term."""
    return max((term.end_date - term.start_date).days - half_term_days(term), 0)


def term_charge(route, term, trip_type='TWO_WAY'):
    if not route or route.one_way_charge in (None, '') or not term:
        return None
    return (Decimal(route.one_way_charge) * TRIPS.get(trip_type, 2) * term_days(term)).quantize(Decimal('0.01'))


def formula(route, term, trip_type='TWO_WAY'):
    return f'KES {route.one_way_charge:,.0f} × {TRIPS.get(trip_type, 2)} × {term_days(term)} days'


def current_term():
    d = timezone.localdate()
    return (Term.objects.filter(start_date__lte=d, end_date__gte=d).first() or Term.objects.filter(is_current=True).first()
            or Term.objects.filter(start_date__gt=d).order_by('start_date').first())


def active_assignment(student):
    return StudentTransportAssignment.objects.filter(student=student, status='ACTIVE').select_related('route').order_by('-start_date').first()


def transport_charge(student, term):
    return FeeCharge.objects.filter(student=student, term=term, fee_item__name=FEE_ITEM).first()


def _item():
    return FeeItem.objects.get_or_create(name=FEE_ITEM, defaults={'description': 'School transport (route charge)'})[0]


def bill(student, route, term, trip_type='TWO_WAY'):
    """Create this term's transport charge once. Returns (charge, created, note)."""
    amount = term_charge(route, term, trip_type)
    if amount is None:
        return None, False, f'{route.name} has no one-way charge set.'
    existing = transport_charge(student, term)
    if existing:
        note = '' if existing.amount == amount else f'This term is already billed KES {existing.amount:,.2f}; adjust it under fee charges if needed.'
        return existing, False, note
    charge = FeeCharge.objects.create(student=student, academic_year=term.academic_year, term=term, fee_item=_item(), amount=amount,
                                      due_date=term.start_date, notes=f'Transport — {route.name}: {formula(route, term, trip_type)}'[:255])
    return charge, True, ''


@transaction.atomic
def set_student_transport(student, route, trip_type='TWO_WAY', user=None):
    """Tick/untick 'uses school transport' for a learner. Returns a message for the user."""
    term = current_term()
    current = active_assignment(student)
    today = timezone.localdate()
    if not route:
        if current:
            current.status, current.end_date = 'ENDED', max(today, current.start_date)
            current.save()
            return f'{student.first_name} no longer uses school transport. Charges already billed stay on the fee account.'
        return ''
    if current and current.route_id == route.pk and current.trip_type == trip_type:
        assignment = current
    else:
        if current:
            current.status, current.end_date = 'ENDED', max(today - timezone.timedelta(days=1), current.start_date)
            current.save()
        year = (term.academic_year if term else AcademicYear.objects.filter(is_current=True).first() or AcademicYear.objects.order_by('-start_date').first())
        if not year:
            return 'Set up the academic year and terms before assigning transport.'
        start = today if not current else max(today, current.start_date + timezone.timedelta(days=1))
        assignment = StudentTransportAssignment.objects.create(student=student, route=route, trip_type=trip_type, academic_year=year, start_date=start)
    if not term:
        return f'{student.first_name} uses {route.name}. No current term to bill yet.'
    charge, created, note = bill(student, route, term, trip_type)
    if created:
        return f'{student.first_name} uses {route.name}: KES {charge.amount:,.2f} added to the fee balance ({formula(route, term, trip_type)}).'
    return f'{student.first_name} uses {route.name}. {note}'.strip()


def bill_term(term, user=None):
    made, skipped, notes = 0, 0, []
    for a in StudentTransportAssignment.objects.filter(status='ACTIVE', start_date__lte=term.end_date, student__status='ACTIVE').select_related('route', 'student'):
        if a.end_date and a.end_date < term.start_date:
            continue
        charge, created, note = bill(a.student, a.route, term, a.trip_type)
        made += int(created)
        skipped += int(not created)
        if note and not created and charge is None:
            notes.append(note)
    return made, skipped, sorted(set(notes))
