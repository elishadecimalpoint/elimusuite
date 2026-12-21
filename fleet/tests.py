from datetime import date
from decimal import Decimal

from django.urls import reverse

from academics.tests import Base
from school.models import Vehicle, Expense, VehicleIncome, JournalEntry
from school.tenant import set_current_school_id, reset_current_school_id


class FleetTests(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)
        self.bus = Vehicle.objects.create(registration='KDA 123A', capacity=60, vehicle_type='BUS')
        self.lorry = Vehicle.objects.create(registration='KCB 456B', capacity=2, vehicle_type='PICKUP', earns_income=True, used_for_learners=False)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def cost(self, **kw):
        d = {'vehicle': self.bus.pk, 'date': '2028-02-01', 'vehicle_cost_type': 'FUEL', 'description': 'Diesel', 'amount': '10000', 'litres': '80',
             'odometer_km': '1000', 'payment_method': 'CASH'}
        d.update(kw)
        return self.client.post(reverse('fleet_cost_create'), d)

    def test_fuel_and_repair_post_to_dedicated_ledger_accounts(self):
        self.staff('bursar1', 'bursar')
        self.assertEqual(self.cost().status_code, 302)
        self.cost(vehicle_cost_type='REPAIR', description='Brake pads', amount='4500', litres='', odometer_km='')
        fuel = Expense.objects.get(vehicle_cost_type='FUEL')
        self.assertEqual(fuel.vehicle, self.bus)
        self.assertEqual(fuel.category, 'Vehicle fuel')
        codes = {l.account.code: l.debit for e in JournalEntry.objects.filter(source_type='EXPENSE') for l in e.lines.all() if l.debit}
        self.assertEqual(codes['5510'], Decimal('10000'))
        self.assertEqual(codes['5520'], Decimal('4500'))
        self.bus.refresh_from_db()
        self.assertEqual(self.bus.odometer_km, 1000)

    def test_odometer_cannot_go_backwards_and_litres_only_for_fuel(self):
        self.staff('bursar2', 'bursar')
        self.cost()
        r = self.cost(date='2028-02-10', odometer_km='900')
        self.assertContains(r, 'Lower than the last reading')
        r = self.cost(vehicle_cost_type='REPAIR', litres='5', odometer_km='')
        self.assertContains(r, 'Litres apply to fuel only')
        self.assertEqual(Expense.objects.filter(vehicle=self.bus).count(), 1)

    def test_fuel_economy_from_consecutive_fills(self):
        self.staff('bursar3', 'bursar')
        self.cost(odometer_km='1000', litres='80')
        self.cost(date='2028-02-10', odometer_km='1400', litres='50', amount='6000')
        r = self.client.get(reverse('fleet_vehicle_detail', args=[self.bus.pk]))
        self.assertContains(r, '8.00 km/l')  # 400 km over 50 litres

    def test_income_only_for_earning_vehicles_and_posts_revenue(self):
        self.staff('bursar4', 'bursar')
        d = {'vehicle': self.lorry.pk, 'date': '2028-03-01', 'income_type': 'GOODS', 'customer': 'Mama Mboga', 'description': 'Carried 40 bags of maize',
             'amount': '3500', 'payment_method': 'MPESA', 'reference': 'QWE123'}
        self.assertEqual(self.client.post(reverse('fleet_income_create'), d).status_code, 302)
        inc = VehicleIncome.objects.get()
        je = JournalEntry.objects.get(source_type='VEHICLE_INCOME', source_reference=f'VI-{inc.pk}')
        lines = {l.account.code: (l.debit, l.credit) for l in je.lines.all()}
        self.assertEqual(lines['4150'], (Decimal('0'), Decimal('3500')))
        self.assertEqual(lines['1020'][0], Decimal('3500'))
        # the school bus does not earn income, so it is not offered in the form
        d['vehicle'] = self.bus.pk
        r = self.client.post(reverse('fleet_income_create'), d)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(VehicleIncome.objects.count(), 1)

    def test_permissions(self):
        self.staff('teach1', 'teacher')
        self.assertEqual(self.client.get(reverse('fleet_home')).status_code, 403)
        self.staff('princ1', 'principal')   # may view but not record
        self.assertEqual(self.client.get(reverse('fleet_home')).status_code, 200)
        self.assertEqual(self.client.get(reverse('fleet_cost_create')).status_code, 403)

    def test_home_totals_and_csv(self):
        self.staff('bursar5', 'bursar')
        self.cost()
        r = self.client.get(reverse('fleet_home'))
        self.assertContains(r, 'KDA 123A')
        self.assertContains(r, '10,000.00')
        csv = self.client.get(reverse('fleet_home') + '?export=csv')
        self.assertIn('KDA 123A', csv.content.decode())
