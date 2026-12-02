from decimal import Decimal

from django.urls import reverse

from academics.tests import Base
from school.models import TransportRoute, FeeCharge, StudentTransportAssignment, Payment, Student
from school.tenant import set_current_school_id, reset_current_school_id
from . import services


class Ctx:
    def __init__(self, pk): self.pk = pk
    def __enter__(self): self.t = set_current_school_id(self.pk)
    def __exit__(self, *a): reset_current_school_id(self.t)


class TransportTests(Base):
    # Base term: 5 Jan 2028 → 4 Apr 2028 = 90 days apart → 90 term days (dates less one day)
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.route = TransportRoute.objects.create(code='LIT', name='Litein', one_way_charge=Decimal('100'))

    def test_formula_one_way_times_two_times_days_less_one(self):
        with Ctx(self.school.pk):
            self.assertEqual(services.term_days(self.term), 90)
            self.assertEqual(services.term_charge(self.route, self.term), Decimal('18000.00'))          # 100 × 2 × 90
            self.assertEqual(services.term_charge(self.route, self.term, 'MORNING'), Decimal('9000.00'))

    def test_route_page_and_learner_tick_on_registration_updates_fee_balance(self):
        self.staff('admin', 'school-admin')
        r = self.client.post(reverse('tr_routes'), {'name': 'Kericho Town', 'one_way_charge': '150'})
        self.assertContains(self.client.get(reverse('tr_routes')), 'Kericho Town')
        with Ctx(self.school.pk):
            kt = TransportRoute.objects.get(name='Kericho Town')
            self.assertTrue(kt.code)
        r = self.client.post(reverse('student_create'), {'first_name': 'Chep', 'last_name': 'Ngeno', 'gender': 'F', 'class_level': self.level.pk,
                                                         'stream': self.stream.pk, 'status': 'ACTIVE', 'admission_date': '2028-01-06',
                                                         'uses_transport': 'on', 'transport_route': kt.pk, 'transport_trip': 'TWO_WAY'}, follow=True)
        with Ctx(self.school.pk):
            s = Student.objects.get(first_name='Chep')
            a = StudentTransportAssignment.objects.get(student=s, status='ACTIVE')
            self.assertEqual(a.route, kt)
        # registering with the tick bills the current term straight onto the fee account
        with Ctx(self.school.pk):
            charge = FeeCharge.objects.get(student=s, term=self.term, fee_item__name='Transport')
            self.assertEqual(charge.amount, Decimal('27000.00'))   # 150 × 2 × 90
            self.assertIn('× 2 × 90 days', charge.notes)
            again, created2, _ = services.bill(s, kt, self.term)
            self.assertFalse(created2)
        r = self.client.get(reverse('student_detail', args=[s.pk]))
        self.assertContains(r, 'Kericho Town')
        # untick on the profile
        self.client.post(reverse('student_edit', args=[s.pk]), {'admission_number': s.admission_number, 'first_name': 'Chep', 'last_name': 'Ngeno', 'gender': 'F',
                                                               'class_level': self.level.pk, 'stream': self.stream.pk, 'status': 'ACTIVE', 'admission_date': '2028-01-06',
                                                               'transport_trip': 'TWO_WAY'})
        with Ctx(self.school.pk):
            self.assertFalse(StudentTransportAssignment.objects.filter(student=s, status='ACTIVE').exists())

    def test_bulk_bill_term_from_learners_page(self):
        self.staff('bursar', 'bursar')
        self.client.post(reverse('tr_learners'), {'admission': 'ADM/2026/0150', 'route': self.route.pk, 'trip': 'TWO_WAY'})
        self.client.post(reverse('tr_learners'), {'admission': 'ADM/2026/0151', 'route': self.route.pk, 'trip': 'MORNING'})
        self.client.post(reverse('tr_learners'), {'action': 'bill', 'term': self.term.pk})
        with Ctx(self.school.pk):
            amounts = sorted(FeeCharge.objects.filter(fee_item__name='Transport', term=self.term).values_list('amount', flat=True))
            self.assertEqual(amounts, [Decimal('9000.00'), Decimal('18000.00')])
        r = self.client.get(reverse('tr_learners') + f'?term={self.term.pk}')
        self.assertContains(r, 'Billed KES 18,000')
        r = self.client.get(reverse('tr_learners') + '?format=excel')
        self.assertIn('spreadsheetml', r['Content-Type'])

    def test_teacher_cannot_manage_routes(self):
        self.staff('t', 'teacher')
        self.assertEqual(self.client.get(reverse('tr_routes')).status_code, 403)
