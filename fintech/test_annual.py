from datetime import date
from decimal import Decimal

from django.urls import reverse

from school.gl_services import LedgerPostingError
from school.models import JournalEntry, Expense, Payment, PaymentAllocation
from .tests import FinanceBase
from . import ipsas, assets as svc
from .annual import annual_pack, cash_reconciliation
from .models import FixedAsset, GrantReceipt, DepreciationRun, ReportingSettings


class FixedAssetTests(FinanceBase):
    def make_asset(self, **kw):
        data = dict(tag='ICT-001', description='Lab computers', category='ICT', acquisition_date=date(2027, 7, 1), cost=Decimal('360000'),
                    useful_life_years=3, funding='BANK')
        data.update(kw)
        with self.ctx():
            a = FixedAsset.objects.create(**data)
            svc.post_acquisition(a)
            return a

    def test_acquisition_depreciation_and_disposal_post_balanced_entries(self):
        a = self.make_asset()
        with self.ctx():
            entry = JournalEntry.objects.get(source_reference=f'FA-{a.pk}')
            self.assertEqual(entry.lines.get(debit__gt=0).account.code, '1530')
            run = svc.run_depreciation(date(2028, 6, 30))
            self.assertAlmostEqual(float(run.total), 120000, delta=0.01)   # one year of a 3-year life
            with self.assertRaises(LedgerPostingError):
                svc.run_depreciation(date(2028, 6, 30))                      # no double charge
            a.refresh_from_db()
            asset, gain = svc.dispose_asset(a, date(2028, 12, 31), Decimal('250000'))
            self.assertEqual(asset.status, 'DISPOSED')
            self.assertGreater(gain, 0)
            pos = ipsas.financial_position(date(2028, 12, 31))
            self.assertTrue(pos['balanced'])
            ppe = sum((g['total'] for g in pos['noncurrent_assets']), Decimal('0'))
            self.assertEqual(ppe, Decimal('0'))                               # cost and depreciation both removed

    def test_land_is_not_depreciated_and_schedule_reconciles(self):
        self.make_asset(tag='LND-1', description='School land', category='LAND', cost=Decimal('5000000'), useful_life_years=0, funding='OPENING')
        b = self.make_asset(tag='BLD-1', description='Classroom block', category='BUILDINGS', cost=Decimal('4000000'), useful_life_years=40, acquisition_date=date(2027, 7, 1))
        with self.ctx():
            svc.run_depreciation(date(2028, 6, 30))
            rows, tot = svc.ppe_schedule(date(2027, 7, 1), date(2028, 6, 30))
            land = next(r for r in rows if r['category'] == 'Land')
            self.assertEqual(land['charge'], Decimal('0'))
            self.assertEqual(tot['cost_cf'], Decimal('9000000'))
            self.assertAlmostEqual(float(tot['charge']), 100000, delta=0.01)
            self.assertEqual(tot['nbv'], tot['cost_cf'] - tot['dep_cf'])

    def test_register_view_adds_asset_and_runs_depreciation(self):
        self.staff('bursar_fa', 'bursar')
        r = self.client.post(reverse('asset_register'), {'action': 'add', 'tag': 'FUR-9', 'description': 'Desks', 'category': 'FURNITURE',
                                                         'acquisition_date': '2028-01-10', 'cost': '80000', 'residual_value': '0',
                                                         'useful_life_years': '', 'funding': 'BANK'})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            a = FixedAsset.objects.get(tag='FUR-9')
            self.assertEqual(a.useful_life_years, 8)
        r = self.client.post(reverse('asset_register'), {'action': 'depreciate', 'run_date': '2028-06-30'})
        with self.ctx():
            self.assertTrue(DepreciationRun.objects.exists())
        self.assertEqual(self.client.get(reverse('asset_detail', args=[a.pk])).status_code, 200)

    def test_teacher_cannot_open_asset_register(self):
        self.staff('t_fa', 'teacher')
        self.assertIn(self.client.get(reverse('asset_register')).status_code, (302, 403))


class GrantAndImpairmentTests(FinanceBase):
    def test_conditional_grant_is_a_liability_until_recognised(self):
        with self.ctx():
            g = GrantReceipt.objects.create(date=date(2028, 2, 1), grantor_type='INFRASTRUCTURE', grantor='Ministry of Education', amount=Decimal('1000000'),
                                            conditional=True, conditions='Build two classrooms')
            svc.post_grant(g)
            perf = ipsas.financial_performance(date(2028, 1, 1), date(2028, 12, 31))
            self.assertEqual(perf['total_revenue'], Decimal('0'))
            pos = ipsas.financial_position(date(2028, 3, 1))
            self.assertEqual(pos['total_liabilities'], Decimal('1000000'))
            svc.recognise_grant(g, date(2028, 5, 1))
            perf = ipsas.financial_performance(date(2028, 1, 1), date(2028, 12, 31))
            self.assertEqual(perf['total_revenue'], Decimal('1000000'))
            self.assertEqual(perf['revenue'][0]['code'], 'REV_NONEXCHANGE')
            cf = ipsas.cash_flow(date(2028, 1, 1), date(2028, 12, 31))
            grants_row = next(r for r in cf['rows'] if 'capitation' in r['label'].lower())
            self.assertEqual(grants_row['amount'], Decimal('1000000'))

    def test_grant_view_records_unconditional_capitation_as_revenue(self):
        self.staff('bursar_gr', 'bursar')
        r = self.client.post(reverse('grant_list'), {'date': '2028-02-01', 'grantor_type': 'CAPITATION', 'grantor': 'MoE FDSE', 'amount': '500000', 'received_into': 'BANK'})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            self.assertEqual(ipsas.financial_performance(date(2028, 1, 1), date(2028, 12, 31))['total_revenue'], Decimal('500000'))

    def test_impairment_follows_ageing_and_adjusts_both_ways(self):
        c = self.charge('10000')
        with self.ctx():
            from datetime import timedelta
            c.due_date = c.created_at.date()
            c.save(update_fields=['due_date'])
            s = svc.settings_for(self.school)
            as_at = c.due_date + timedelta(days=200)
            entry, target, change = svc.post_impairment(s, as_at)
            self.assertEqual(target, Decimal('5000.00'))  # over 180 days at 50%
            self.assertEqual(svc.current_allowance(as_at), Decimal('5000.00'))
            s.impairment_over_180 = Decimal('20')
            s.save()
            entry2, target2, change2 = svc.post_impairment(s, as_at + timedelta(days=1))
            self.assertEqual(change2, Decimal('-3000.00'))
            self.assertEqual(svc.current_allowance(as_at + timedelta(days=1)), Decimal('2000.00'))


class AnnualReportTests(FinanceBase):
    def seed(self):
        self.charge('50000')
        with self.ctx():
            Expense.objects.create(category='Salaries', description='BOM staff', amount=Decimal('20000'), date=date(2028, 3, 1), payment_method='BANK')
            g = GrantReceipt.objects.create(date=date(2028, 2, 1), grantor_type='CAPITATION', grantor='MoE', amount=Decimal('100000'))
            svc.post_grant(g)
            a = FixedAsset.objects.create(tag='V-1', description='School bus', category='VEHICLES', acquisition_date=date(2027, 7, 1), cost=Decimal('4800000'),
                                          useful_life_years=4, funding='DONATED')
            svc.post_acquisition(a)
            svc.run_depreciation(date(2028, 6, 30))

    def test_fiscal_year_defaults_to_july_june(self):
        with self.ctx():
            s = svc.settings_for(self.school)
            self.assertEqual(s.fiscal_year(date(2028, 3, 10)), (date(2027, 7, 1), date(2028, 6, 30)))
            self.assertEqual(s.fiscal_year(date(2028, 8, 10)), (date(2028, 7, 1), date(2029, 6, 30)))

    def test_pack_has_comparatives_and_reconciles(self):
        self.seed()
        with self.ctx():
            pack = annual_pack(self.school, date(2027, 7, 1), date(2028, 6, 30))
            self.assertEqual(pack['plabel'], '2026/27')
            self.assertTrue(pack['pos']['balanced'])
            self.assertTrue(pack['cash']['reconciles'])
            self.assertTrue(pack['changes']['cur']['reconciles'])
            dep = next(g for g in pack['perf']['expenses'] if g['code'] == 'EXP_DEPRECIATION')
            self.assertEqual(dep['cur'], Decimal('1200000.00'))
            self.assertEqual(dep['pri'], Decimal('0'))
            recon = cash_reconciliation(date(2027, 7, 1), date(2028, 6, 30))
            self.assertLess(abs(recon['difference']), Decimal('1'), recon)

    def test_annual_report_page_pdf_and_excel(self):
        self.seed()
        self.staff('princ_ar', 'principal')
        r = self.client.get(reverse('annual_report'), {'year': '2027-07-01'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'FY 2027/28')
        pdf = self.client.get(reverse('annual_report'), {'year': '2027-07-01', 'export': 'pdf'})
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertGreater(len(pdf.content), 5000)
        xl = self.client.get(reverse('annual_report'), {'year': '2027-07-01', 'export': 'xlsx'})
        self.assertTrue(xl.content.startswith(b'PK'))
        for name in ('reporting_settings', 'grant_list', 'impairment', 'ipsas_statements'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_reporting_settings_save(self):
        self.staff('bursar_rs', 'bursar')
        with self.ctx():
            s = svc.settings_for(self.school)
        data = {f: getattr(s, f) for f in ('financial_year_start_month', 'entity_type', 'auditors', 'impairment_0_30', 'impairment_31_90',
                                           'impairment_91_180', 'impairment_over_180', 'accounting_policies', 'management_responsibility')}
        data.update(principal_name='J. Kamau', board_chair_name='R. Wanjiru')
        r = self.client.post(reverse('reporting_settings'), data)
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            self.assertEqual(ReportingSettings.objects.get().principal_name, 'J. Kamau')
