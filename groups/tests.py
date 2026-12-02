from decimal import Decimal

from django.contrib.auth.models import User
from django.urls import reverse

from academics.tests import Base, PW
from school.models import SchoolProfile, Student, ClassLevel, FeeItem, FeeCharge, AcademicYear, Term
from school.tenant import set_current_school_id, reset_current_school_id
from .models import SchoolGroup


class GroupDashboardTests(Base):
    def test_group_admin_sees_combined_figures_only_for_group(self):
        other = SchoolProfile.objects.create(name='Riverside Girls', status='ACTIVE', payment_status='VERIFIED')
        outsider = SchoolProfile.objects.create(name='Not In Group', status='ACTIVE')
        t = set_current_school_id(other.pk)
        try:
            lvl = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
            Student.objects.create(admission_number='R1', first_name='Wanjiru', last_name='K', class_level=lvl, gender='F')
        finally:
            reset_current_school_id(t)
        g = SchoolGroup.objects.create(name='Diocese of Kericho Schools')
        g.schools.add(self.school, other)
        boss = self.staff('groupboss', 'principal')
        g.admins.add(boss)
        r = self.client.get(reverse('group_home'), follow=True)
        self.assertContains(r, 'Riverside Girls')
        self.assertContains(r, 'Hillside Academy')
        self.assertNotContains(r, 'Not In Group')
        self.assertEqual(r.context['sp_kpis'][1][1], '3')
        self.assertEqual(self.client.get(reverse('group_dashboard', args=[g.pk]) + '?export=xlsx').status_code, 200)
        self.staff('stranger', 'teacher')
        self.assertEqual(self.client.get(reverse('group_dashboard', args=[g.pk])).status_code, 404)


class GroupManagementTests(Base):
    def test_owner_creates_and_edits_group_in_browser_flow(self):
        other = SchoolProfile.objects.create(name='Riverside Girls', status='ACTIVE')
        boss = User.objects.create_user('sponsorboss', password=PW)
        owner = User.objects.create_superuser('owner2', 'o@x.com', PW)
        self.client.force_login(owner)
        r = self.client.post(reverse('group_home'), {'name': 'AIC Schools', 'description': 'Sponsor', 'schools': [self.school.pk, other.pk], 'admins': [boss.pk]})
        g = SchoolGroup.objects.get(name='AIC Schools')
        self.assertRedirects(r, reverse('group_dashboard', args=[g.pk]))
        self.assertEqual(set(g.schools.values_list('pk', flat=True)), {self.school.pk, other.pk})
        self.client.post(reverse('group_dashboard', args=[g.pk]), {'name': 'AIC Schools', 'description': 'Sponsor', 'schools': [self.school.pk], 'admins': [boss.pk]})
        self.assertEqual(g.schools.count(), 1)

    def test_group_admin_with_no_school_account_can_open_dashboard(self):
        g = SchoolGroup.objects.create(name='Sub-county office')
        g.schools.add(self.school)
        boss = User.objects.create_user('scdo', password=PW)  # not a member of any school
        g.admins.add(boss)
        self.client.force_login(boss)
        r = self.client.get(reverse('group_home'), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Hillside Academy')
        self.assertEqual(self.client.post(reverse('group_dashboard', args=[g.pk]), {'name': 'Hacked'}).status_code, 200)
        g.refresh_from_db()
        self.assertEqual(g.name, 'Sub-county office')  # only the platform owner can edit

    def test_fee_figures_are_correct(self):
        from decimal import Decimal
        from school.models import Payment
        g = SchoolGroup.objects.create(name='Fees check')
        g.schools.add(self.school)
        t = set_current_school_id(self.school.pk)
        try:
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
            Payment.objects.create(student=self.student, term=self.term, amount=Decimal('4000'), receipt_number='R1')
        finally:
            reset_current_school_id(t)
        self.client.force_login(User.objects.create_superuser('own3', 'a@b.c', PW))
        r = self.client.get(reverse('group_dashboard', args=[g.pk]))
        self.assertContains(r, '10,000.00')
        self.assertContains(r, '6,000.00')
        self.assertContains(r, '40%')


class PricingTests(Base):
    def test_single_and_group_prices_include_vat(self):
        from decimal import Decimal
        from school.pricing import quote_school, quote_group, split
        self.assertEqual(split(Decimal('25000')), (Decimal('21739.13'), Decimal('3260.87'), Decimal('25000.00')))
        q = quote_school(self.school)
        self.assertEqual(q['total'], Decimal('25000.00'))
        self.assertIsNone(q['group'])
        g = SchoolGroup.objects.create(name='Chain')
        g.schools.add(self.school)
        self.assertEqual(quote_school(self.school)['total'], Decimal('25000.00'))   # a group of one gets no group rate
        others = [SchoolProfile.objects.create(name=f'S{i}', status='ACTIVE') for i in range(2)]
        g.schools.add(*others)
        self.assertEqual(quote_school(self.school)['total'], Decimal('18000.00'))
        gq = quote_group(g)
        self.assertEqual((gq['schools'], gq['total'], gq['net'], gq['vat'], gq['saving']),
                         (3, Decimal('54000.00'), Decimal('46956.52'), Decimal('7043.48'), Decimal('21000')))

    def test_invoices_and_price_shown(self):
        g = SchoolGroup.objects.create(name='Chain 2')
        g.schools.add(self.school, SchoolProfile.objects.create(name='Twin', status='ACTIVE'))
        self.staff('payadmin', 'school-admin')
        r = self.client.get(reverse('school_invoice'))
        self.assertEqual(r['Content-Type'], 'application/pdf')
        owner = User.objects.create_superuser('own9', 'o@o.o', PW)
        self.client.force_login(owner)
        self.assertContains(self.client.get(reverse('group_dashboard', args=[g.pk])), 'KES 36,000.00 / year')
        self.assertEqual(self.client.get(reverse('group_invoice', args=[g.pk]))['Content-Type'], 'application/pdf')
        self.assertContains(self.client.get(reverse('platform_school_list')), 'KES 18,000')
        self.client.logout()
        self.assertContains(self.client.get(reverse('school_register')), '25,000 per school per year')


class LandingPageTests(Base):
    def test_visitors_see_landing_with_registration_and_prices(self):
        r = self.client.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Register your school')
        self.assertContains(r, reverse('school_register'))
        self.assertContains(r, 'KES 25,000')
        self.assertContains(r, 'KES 18,000')
        self.assertNotContains(r, 'KCSE')

    def test_signed_in_staff_still_get_dashboard(self):
        self.staff('dash1', 'school-admin')
        r = self.client.get('/')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'Run your whole school from one simple system')
