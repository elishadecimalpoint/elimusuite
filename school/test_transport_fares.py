from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse

from academics.tests import Base
from school.models import TransportRoute, TransportStop, TransportFare, Vehicle, StudentTransportAssignment, TransportInvoice, Term
from school.tenant import set_current_school_id, reset_current_school_id


class TransportFareTests(Base):
    def test_register_route_set_fares_and_bill_by_trip_type(self):
        self.staff('tr_bursar', 'bursar')
        r = self.client.post(reverse('transport_setup'), {'code': 'R7', 'name': 'Kericho Road', 'distance_km': '12.5', 'active': 'on'})
        route = TransportRoute.all_objects.get(code='R7')
        self.assertRedirects(r, reverse('transport_route_fares', args=[route.pk]))
        self.client.post(reverse('transport_route_fares', args=[route.pk]), {'action': 'add_stop', 'stop_name': 'Junction', 'term': self.term.pk})
        stop = TransportStop.all_objects.get(route=route, name='Junction')
        self.client.post(reverse('transport_route_fares', args=[route.pk]), {
            'action': 'save_fares', 'term': self.term.pk, 'due_date': '2028-01-31',
            'fare_0_TWO_WAY': '6,000', 'fare_0_MORNING': '3500', f'fare_{stop.pk}_TWO_WAY': '8000', 'fare_0_EVENING': '-5'})
        fares = TransportFare.all_objects.filter(route=route, term=self.term)
        self.assertEqual(fares.count(), 3)  # negative ignored
        self.assertEqual(fares.get(stop=stop).amount, Decimal('8000'))
        token = set_current_school_id(self.school.pk)
        StudentTransportAssignment.objects.create(student=self.student, route=route, pickup_stop=stop, academic_year=self.year, start_date=date(2028, 1, 5))
        StudentTransportAssignment.objects.create(student=self.other, route=route, trip_type='MORNING', academic_year=self.year, start_date=date(2028, 1, 5))
        from school.models import Student
        third = Student.objects.create(admission_number='ADM/9', first_name='Eve', last_name='Ning', class_level=self.level)
        StudentTransportAssignment.objects.create(student=third, route=route, trip_type='EVENING', academic_year=self.year, start_date=date(2028, 1, 5))
        reset_current_school_id(token)
        r = self.client.post(reverse('transport_generate_invoices'), {'academic_year': self.year.pk, 'term': self.term.pk}, follow=True)
        self.assertEqual(TransportInvoice.all_objects.get(student=self.student).amount_due, Decimal('8000'))   # stop fare wins
        inv = TransportInvoice.all_objects.get(student=self.other)
        self.assertEqual(inv.amount_due, Decimal('3500'))                                                     # morning fare
        self.assertEqual(str(inv.due_date), '2028-01-31')
        self.assertFalse(TransportInvoice.all_objects.filter(student=third).exists())                         # no evening fare: not billed
        self.assertContains(r, 'not billed because no fare applies')
        page = self.client.get(reverse('transport_manifest') + f'?route={route.pk}&trip=MORNING')
        self.assertContains(page, 'Baraka')
        self.assertContains(page, '0700000000')   # guardian phone
        self.assertNotContains(page, 'Eve Ning')  # evening-only learner not on the morning sheet

    def test_copy_fares_vehicle_alerts_and_permissions(self):
        token = set_current_school_id(self.school.pk)
        v = Vehicle.objects.create(registration='KDA 123A', capacity=1, insurance_expiry=date.today() + timedelta(days=5))
        route = TransportRoute.objects.create(code='R1', name='Town', vehicle=v)
        TransportFare.objects.create(route=route, term=self.term, academic_year=self.year, amount=Decimal('5000'))
        StudentTransportAssignment.objects.create(student=self.student, route=route, academic_year=self.year, start_date=date(2028, 1, 5))
        StudentTransportAssignment.objects.create(student=self.other, route=route, academic_year=self.year, start_date=date(2028, 1, 5))
        reset_current_school_id(token)
        self.staff('tr_b2', 'bursar')
        page = self.client.get(reverse('transport_setup'))
        self.assertContains(page, 'expiring within 30 days')
        self.assertContains(page, 'seats 1')
        self.client.post(reverse('transport_route_fares', args=[route.pk]), {'action': 'copy', 'term': self.term2.pk, 'from_term': self.term.pk})
        self.assertEqual(TransportFare.all_objects.get(route=route, term=self.term2).amount, Decimal('5000'))
        self.client.logout()
        self.staff('tr_teacher', 'teacher')
        self.assertEqual(self.client.get(reverse('transport_setup')).status_code, 403)
