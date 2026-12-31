"""Tests for boarding, welfare, stores, bursaries, fee reminders, cover planner, A/B weeks, payroll extras, groups, support and WhatsApp sharing."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone

from academics.tests import Base, PW
from school.models import FeeItem, FeeCharge, Payment, StaffMember, SchoolProfile, Guardian, SMSMessage
from school.tenant import set_current_school_id, reset_current_school_id


class T(Base):
    def ctx(self):
        return _Ctx(self.school.pk)

    def charge(self, student, amount):
        with self.ctx():
            item = FeeItem.objects.get_or_create(name='Tuition')[0]
            return FeeCharge.objects.create(student=student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal(amount))


class _Ctx:
    def __init__(self, sid):
        self.sid = sid

    def __enter__(self):
        self.t = set_current_school_id(self.sid)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


class BoardingTests(T):
    def test_hostel_rooms_allocation_exeat(self):
        from boarding.models import Hostel, Room, Allocation, Exeat
        self.staff('dp', 'deputy-principal')
        r = self.client.post('/boarding/', {'name': 'Kilimanjaro', 'gender': 'MIXED', 'term_fee': '5000', 'active': 'on'})
        h = Hostel.all_objects.get(name='Kilimanjaro')
        self.assertRedirects(r, f'/boarding/hostels/{h.pk}/')
        self.client.post(f'/boarding/hostels/{h.pk}/', {'names': '1-3', 'beds': '2'})
        self.assertEqual(Room.all_objects.filter(hostel=h).count(), 3)
        room = Room.all_objects.get(hostel=h, name='1')
        self.client.post('/boarding/boarders/', {'student': self.student.pk, 'hostel': h.pk, 'room': room.pk, 'bed': '1', 'start_date': '2028-01-05'})
        self.assertTrue(Allocation.all_objects.filter(student=self.student, active=True).exists())
        r = self.client.post('/boarding/boarders/', {'student': self.other.pk, 'hostel': h.pk, 'room': room.pk, 'bed': '1', 'start_date': '2028-01-05'})
        self.assertContains(r, 'already allocated')
        self.assertEqual(self.client.get('/boarding/').status_code, 200)
        self.assertEqual(self.client.get('/boarding/boarders/?export=xlsx').status_code, 200)
        now = timezone.now()
        self.client.post('/boarding/exeats/', {'student': self.student.pk, 'kind': 'EXEAT', 'reason': 'Family function', 'leave_at': (now).strftime('%Y-%m-%dT%H:%M'),
                                               'return_by': (now + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M'), 'picked_by': 'Mary'})
        ex = Exeat.all_objects.get(student=self.student)
        for act in ('approve', 'out', 'returned'):
            self.client.post('/boarding/exeats/', {'act': act, 'pk': ex.pk})
        ex.refresh_from_db()
        self.assertEqual(ex.status, 'RETURNED')
        self.assertTrue(ex.gate_code)
        self.assertEqual(SMSMessage.all_objects.filter(recipient='0700000000').count(), 2)

    def test_bill_boarding_fee_once(self):
        from boarding.models import Hostel, Allocation
        with self.ctx():
            h = Hostel.objects.create(name='Elgon', gender='MIXED', term_fee=Decimal('6000'))
            Allocation.objects.create(student=self.student, hostel=h)
        self.staff('bur', 'school-admin')
        with mock.patch('transport.services.current_term', return_value=self.term):
            self.client.post('/boarding/boarders/', {'bill': '1'})
            self.client.post('/boarding/boarders/', {'bill': '1'})
        self.assertEqual(FeeCharge.all_objects.filter(student=self.student, fee_item__name='Boarding').count(), 1)

    def test_teacher_cannot_manage_boarding(self):
        self.staff('t1', 'teacher')
        self.assertEqual(self.client.get('/boarding/').status_code, 403)


class WelfareTests(T):
    def test_discipline_health_clubs(self):
        from welfare.models import DisciplineCase, HealthProfile, SickBayVisit, Club, ClubMember
        self.staff('dp2', 'deputy-principal')
        self.client.post('/discipline/', {'student': self.student.pk, 'date': '2028-02-01', 'category': 'LATENESS', 'severity': 'MINOR', 'description': 'Late 3 times',
                                          'action': 'WARNING', 'notify_parent': 'on'})
        c = DisciplineCase.all_objects.get(student=self.student)
        self.assertIsNotNone(c.parent_notified_at)
        self.assertEqual(self.client.get(f'/discipline/{c.pk}/').status_code, 200)
        self.client.post('/sick-bay/health-profiles/', {'student': self.student.pk, 'allergies': 'Penicillin', 'blood_group': 'O+'})
        self.assertTrue(HealthProfile.all_objects.get(student=self.student).flagged)
        self.client.post('/sick-bay/', {'student': self.student.pk, 'visited_at': '2028-02-02T10:00', 'complaint': 'Headache', 'outcome': 'CLASS'})
        self.assertEqual(SickBayVisit.all_objects.count(), 1)
        self.assertContains(self.client.get('/sick-bay/'), 'Allergy')
        self.client.post('/clubs/', {'name': 'Science Club', 'kind': 'CLUB', 'active': 'on'})
        club = Club.all_objects.get(name='Science Club')
        self.client.post(f'/clubs/{club.pk}/', {'form': 'members', 'students': [self.student.pk, self.other.pk], 'role': 'MEMBER'})
        self.client.post(f'/clubs/{club.pk}/', {'form': 'activity', 'date': '2028-02-03', 'title': 'Science fair prep', 'attendance': '20'})
        self.assertEqual(ClubMember.all_objects.filter(club=club).count(), 2)
        r = self.client.get(f'/students/{self.student.pk}/welfare/')
        self.assertContains(r, 'Penicillin')
        self.assertContains(r, 'Science Club')

    def test_health_is_confidential_for_teachers(self):
        self.staff('t2', 'teacher')
        self.assertEqual(self.client.get('/sick-bay/').status_code, 403)
        self.assertEqual(self.client.get('/discipline/').status_code, 200)


class StoresTests(T):
    def test_weighted_cost_and_no_negative_stock(self):
        from stores.models import StoreItem
        self.staff('b1', 'bursar')
        self.client.post('/stores/', {'name': 'Maize', 'category': 'FOOD', 'unit': 'bags', 'reorder_level': '5', 'opening_qty': '10', 'opening_cost': '3000', 'active': 'on'})
        it = StoreItem.all_objects.get(name='Maize')
        self.client.post('/stores/movements/', {'item': it.pk, 'kind': 'RECEIPT', 'date': '2028-02-01', 'quantity': '10', 'unit_cost': '4000'})
        it.refresh_from_db()
        self.assertEqual(it.quantity, Decimal('20'))
        self.assertEqual(it.avg_cost, Decimal('3500.00'))
        r = self.client.post('/stores/movements/', {'item': it.pk, 'kind': 'ISSUE', 'date': '2028-02-02', 'quantity': '50', 'issued_to': 'Kitchen'})
        self.assertContains(r, 'Only 20')
        self.client.post('/stores/movements/', {'item': it.pk, 'kind': 'ISSUE', 'date': '2028-02-02', 'quantity': '16', 'issued_to': 'Kitchen'})
        it.refresh_from_db()
        self.assertEqual(it.quantity, Decimal('4'))
        self.assertTrue(it.low)
        self.assertEqual(self.client.get('/stores/?export=xlsx').status_code, 200)
        self.assertEqual(self.client.get(f'/stores/items/{it.pk}/').status_code, 200)


class BursaryTests(T):
    def test_internal_bursary_and_sponsor_remittance(self):
        from bursaries.models import Sponsor, BursaryAward
        from parentcomms.services import fee_balance
        self.charge(self.student, '20000')
        self.charge(self.other, '20000')
        self.staff('b2', 'bursar')
        self.client.post('/bursaries/', {'student': self.student.pk, 'term': self.term.pk, 'amount': '5000', 'awarded_on': '2028-01-10'})
        with self.ctx():
            self.assertEqual(fee_balance(self.student), Decimal('15000'))
            self.assertTrue(Payment.objects.filter(method='BURSARY').exists())
        self.client.post('/bursaries/sponsors/', {'name': 'Kipkelion CDF', 'kind': 'CDF', 'active': 'on'})
        sp = Sponsor.all_objects.get(name='Kipkelion CDF')
        for s, amt in ((self.student, '4000'), (self.other, '6000')):
            self.client.post('/bursaries/', {'student': s.pk, 'sponsor': sp.pk, 'term': self.term.pk, 'amount': amt, 'awarded_on': '2028-01-11'})
        with self.ctx():
            self.assertEqual(fee_balance(self.other), Decimal('20000'))  # pledge only
        self.assertEqual(self.client.get(f'/bursaries/sponsors/{sp.pk}/?format=pdf').status_code, 200)
        self.assertEqual(self.client.get(f'/bursaries/sponsors/{sp.pk}/?format=xlsx').status_code, 200)
        self.client.post(f'/bursaries/sponsors/{sp.pk}/', {'date': '2028-02-01', 'amount': '7000', 'method': 'CHEQUE', 'reference': 'CHQ 1001'})
        with self.ctx():
            self.assertEqual(fee_balance(self.student), Decimal('11000'))
            self.assertEqual(fee_balance(self.other), Decimal('17000'))
            a = BursaryAward.objects.get(student=self.other, sponsor=sp)
            self.assertEqual(a.status, 'PART')
            self.assertEqual(Payment.objects.filter(method='SPONSOR').count(), 2)

    def test_cashier_cannot_pick_bursary_method(self):
        from school.finance_forms import PaymentForm
        with self.ctx():
            self.assertNotIn('BURSARY', dict(PaymentForm().fields['method'].choices))


class FeeReminderTests(T):
    def test_last_day_of_month_sends_once_to_debtors(self):
        from parentcomms.models import FeeReminderRun, FeeReminderSettings
        self.charge(self.student, '12500')
        call_command('send_fee_reminders', date='2028-02-27')
        self.assertEqual(FeeReminderRun.all_objects.count(), 0)          # not the last day
        call_command('send_fee_reminders', date='2028-02-29')            # leap-year month end
        call_command('send_fee_reminders', date='2028-02-29')            # second run same month: skipped
        runs = FeeReminderRun.all_objects.filter(school=self.school)
        self.assertEqual(runs.count(), 1)
        self.assertEqual(runs[0].learners, 1)
        sms = SMSMessage.all_objects.filter(recipient='0700000000').last()
        self.assertIn('12,500', sms.message)
        self.assertIn('ADM/2026/0150', sms.message)
        with self.ctx():
            cfg = FeeReminderSettings.for_school(self.school.pk)
            cfg.enabled = False
            cfg.save()
        call_command('send_fee_reminders', date='2028-03-31')
        self.assertEqual(FeeReminderRun.all_objects.filter(school=self.school).count(), 1)

    def test_settings_page_and_send_now(self):
        from parentcomms.models import FeeReminderRun
        self.charge(self.student, '3000')
        self.staff('b3', 'bursar')
        self.assertContains(self.client.get('/parents/fee-reminders/'), 'next automatic send')
        self.client.post('/parents/fee-reminders/', {'send_now': '1'})
        self.assertEqual(FeeReminderRun.all_objects.filter(trigger='MANUAL').count(), 1)


class SupportAndShareTests(T):
    def test_help_page_and_floating_buttons(self):
        self.staff('a1', 'school-admin')
        r = self.client.get('/help/')
        self.assertContains(r, 'wa.me/254728907096')
        self.assertContains(r, 'tel:+254728907096')
        self.assertContains(self.client.get('/students/'), 'wa.me/254728907096')

    def test_whatsapp_report_card_link_and_public_pdf(self):
        from academics.models import ReportCard
        from academics import services
        with self.ctx():
            card = services.build_card(self.student, self.term) if hasattr(services, 'build_card') else None
        if card is None:
            with self.ctx():
                card = ReportCard.objects.create(student=self.student, term=self.term, class_level=self.level, stream=self.stream)
        with self.ctx():
            card.status = 'PUBLISHED'
            card.save()
            card.refresh_from_db()
        self.assertTrue(card.verification_code)
        self.staff('a2', 'school-admin')
        r = self.client.get('/report-cards/')
        self.assertContains(r, 'wa.me/254700000000')
        self.client.logout()
        r = self.client.get(f'/verify/{card.verification_code}/pdf/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/pdf')
        self.assertEqual(self.client.get('/verify/NOPE1234/pdf/').status_code, 404)


class ResourcesFreeTests(T):
    def test_free_signup_gives_member_access(self):
        from resources.access import access_summary
        from resources.models import LibrarySettings
        cfg = LibrarySettings.load()
        cfg.free_membership = True   # free mode is now opt-in
        cfg.save()
        r = self.client.post('/membership/join/', {'full_name': 'Jane Doe', 'username': 'janedoe@gmail.com', 'phone': '0711111111', 'email': 'j@gmail.com',
                                                  'password': 'Str0ngPass!2026'}, follow=True)
        u = User.objects.get(username='janedoe@gmail.com')
        req = type('R', (), {'user': u})()
        self.assertTrue(access_summary(req)['member'])
