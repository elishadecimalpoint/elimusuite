"""Fare resolution for transport billing (most specific fare wins)."""
from .models import TransportFare, TransportRouteRate


def resolve_fare(assignment, academic_year, term):
    """Return (amount, fare, route_rate, source) or (None, None, rate, reason) when no fare applies.

    Order: stop fare for the trip type → whole-route fare for the trip type →
    (two-way only) the stop's termly price → the route's termly charge.
    One-way trips are never billed at a two-way price.
    """
    trip = assignment.trip_type or 'TWO_WAY'
    rate = TransportRouteRate.objects.filter(route_id=assignment.route_id, academic_year=academic_year, term=term, active=True).first()
    base = TransportFare.objects.filter(route_id=assignment.route_id, term=term, trip_type=trip)
    if assignment.pickup_stop_id:
        fare = base.filter(stop_id=assignment.pickup_stop_id).first()
        if fare:
            return fare.amount, fare, rate, 'Pickup-point fare'
    fare = base.filter(stop__isnull=True).first()
    if fare:
        return fare.amount, fare, rate, 'Route fare'
    if trip == 'TWO_WAY':
        if assignment.pickup_stop_id and assignment.pickup_stop.term_amount:
            return assignment.pickup_stop.term_amount, None, rate, 'Pickup-point price'
        if rate:
            return rate.amount, None, rate, 'Route charge'
    return None, None, rate, f'No {assignment.get_trip_type_display().lower()} fare set'
