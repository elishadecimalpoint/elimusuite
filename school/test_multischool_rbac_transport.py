from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .access_control import ensure_default_roles
from .models import (
    AcademicYear, ClassLevel, FeeCharge, Payment, SchoolMembership,
    SchoolProfile, SchoolRole, Student, StudentTransportAssignment,
    Term, TransportInvoice, TransportPayment, TransportRoute, TransportRouteRate,
)
from .tenant import set_current_school_id, reset_current_school_id

User = get_user_model()


class SchoolRBACAndTransportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.school = SchoolProfile.objects.create(
            name='RBAC Test School', school_type='COMPREHENSIVE', status='ACTIVE'
        )
        ensure_default_roles(cls.school)

    def make_user(self, username, role_code):
        user = User.objects.create_user(
            username=username, password='SafeTestPassword!2026', is_staff=True
        )
        membership = SchoolMembership.objects.create(
            school=self.school, user=user, is_active=True
        )
        membership.roles.add(SchoolRole.objects.get(school=self.school, code=role_code))
        return user

    def test_school_admin_cannot_open_finance_or_see_dashboard_finance_summary(self):
        user = self.make_user('rbac_school_admin', 'school-admin')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 403)
        dashboard = self.client.get(reverse('dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertNotContains(dashboard, 'Recorded fee balance')
        self.assertNotContains(dashboard, 'Total payments')

    def test_principal_can_view_finance_but_cannot_record_payments(self):
        user = self.make_user('rbac_principal', 'principal')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('payment_create')).status_code, 403)

    def test_bursar_can_view_and_manage_finance(self):
        user = self.make_user('rbac_bursar', 'bursar')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('payment_create')).status_code, 200)

    def test_teacher_cannot_register_or_delete_students(self):
        user = self.make_user('rbac_teacher', 'teacher')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('student_create')).status_code, 403)
        # Permission is checked before the view looks up the provided staff ID.
        self.assertEqual(self.client.post('/staff/99999/toggle/').status_code, 403)

    def test_school_admin_cannot_assign_themselves_unheld_finance_privileges(self):
        admin = self.make_user('rbac_admin_role_mgr', 'school-admin')
        self.client.force_login(admin)
        response = self.client.get(reverse('school_user_access'))
        self.assertEqual(response.status_code, 200)
        create_roles = response.context['create_form'].fields['roles'].queryset
        self.assertFalse(create_roles.filter(code='bursar').exists())
        self.assertFalse(create_roles.filter(code='principal').exists())

    def test_school_admin_cannot_edit_a_privileged_bursar_membership(self):
        admin = self.make_user('rbac_admin_cannot_edit_bursar', 'school-admin')
        bursar = self.make_user('rbac_bursar_protected', 'bursar')
        membership = SchoolMembership.objects.get(school=self.school, user=bursar)
        self.client.force_login(admin)
        response = self.client.get(reverse('school_user_edit', args=[membership.pk]))
        self.assertEqual(response.status_code, 403)

    def test_examination_officer_can_create_exams_but_not_register_students(self):
        user = self.make_user('rbac_exam_officer', 'examination-officer')
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse('examination_create')).status_code, 200)
        self.assertEqual(self.client.get(reverse('student_create')).status_code, 403)

    def test_student_transport_payment_is_separate_from_regular_school_fees(self):
        token = set_current_school_id(self.school.pk)
        try:
            level = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
            student = Student.objects.create(
                admission_number='TRN-TEST-001', first_name='Amina', last_name='Test',
                class_level=level, admission_date=date(2027, 1, 5), status='ACTIVE',
            )
            year = AcademicYear.objects.create(
                name='2027', start_date=date(2027, 1, 1), end_date=date(2027, 12, 31)
            )
            term = Term.objects.create(
                academic_year=year, name='Term 1',
                start_date=date(2027, 1, 1), end_date=date(2027, 4, 30),
            )
            route = TransportRoute.objects.create(code='R-TEST', name='Town Route')
            assignment = StudentTransportAssignment.objects.create(
                student=student, route=route, academic_year=year,
                start_date=date(2027, 1, 1), status='ACTIVE',
            )
            rate = TransportRouteRate.objects.create(
                route=route, academic_year=year, term=term, amount=Decimal('15000.00'),
            )
            invoice = TransportInvoice.objects.create(
                school=self.school, invoice_number='TRN-2027-T1-001', student=student,
                academic_year=year, term=term, assignment=assignment,
                route_rate=rate, amount_due=Decimal('15000.00'),
            )
            TransportPayment.objects.create(
                invoice=invoice, receipt_number='TRP-TEST-001', amount=Decimal('5000.00'),
                method='MPESA', reference='TEST-MPESA-001',
            )
            self.assertEqual(invoice.balance, Decimal('10000.00'))
            self.assertFalse(FeeCharge.objects.filter(student=student).exists())
            self.assertFalse(Payment.objects.filter(student=student).exists())
            self.assertEqual(TransportInvoice.objects.filter(student=student).count(), 1)
        finally:
            reset_current_school_id(token)

    def test_public_school_registration_starts_trial_and_admin_role(self):
        response = self.client.post(reverse('school_register'), {
            'school_name': 'Self Service School',
            'kra_pin': 'P051234567Z', 'registrant_role': 'OWNER', 'ownership': 'PRIVATE',
            'school_type': 'COMPREHENSIVE',
            'school_code': 'SELF-001',
            'address': 'Bomet County',
            'phone': '0700000000',
            'school_email': 'selfservice-school@example.test',
            'username': 'selfservice_owner@gmail.com',
            'admin_phone': '0712345678', 'admin_name': 'Jane Example',
            'admin_email': 'selfservice-owner@gmail.com',
            'password1': 'VeryStrong-Test-Password-2026!X',
            'password2': 'VeryStrong-Test-Password-2026!X',
        })
        self.assertEqual(response.status_code, 200)
        school = SchoolProfile.objects.get(name='Self Service School')
        self.assertEqual(school.status, 'ACTIVE')       # one-month free trial
        self.assertTrue(school.on_trial)
        membership = SchoolMembership.objects.get(school=school, user__username='selfservice_owner@gmail.com')
        self.assertTrue(membership.roles.filter(code='school-admin').exists())

    def test_deactivated_membership_does_not_fall_back_to_portal_access(self):
        user = User.objects.create_user(username='rbac_disabled_portal', password='SafeTestPassword!2026')
        membership = SchoolMembership.objects.create(school=self.school, user=user, is_active=False)
        membership.roles.add(SchoolRole.objects.get(school=self.school, code='student'))
        token = set_current_school_id(self.school.pk)
        try:
            level = ClassLevel.objects.create(name='Portal Grade')
            Student.objects.create(
                admission_number='PORTAL-DISABLED-001', first_name='Disabled', last_name='Portal',
                class_level=level, user=user, status='ACTIVE',
            )
        finally:
            reset_current_school_id(token)
        self.client.force_login(user)
        response = self.client.get(reverse('portal_home'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/schools/no-access/', response.url)

    def test_students_are_scoped_to_the_active_school(self):
        other_school = SchoolProfile.objects.create(
            name='Other Test School', school_type='COMPREHENSIVE', status='ACTIVE'
        )
        token = set_current_school_id(self.school.pk)
        try:
            level_one = ClassLevel.objects.create(name='Grade 7')
            Student.objects.create(
                admission_number='RBAC-A-001', first_name='School', last_name='One',
                class_level=level_one,
            )
        finally:
            reset_current_school_id(token)
        token = set_current_school_id(other_school.pk)
        try:
            level_two = ClassLevel.objects.create(name='Grade 7')
            Student.objects.create(
                admission_number='RBAC-B-001', first_name='School', last_name='Two',
                class_level=level_two,
            )
            self.assertEqual(Student.objects.count(), 1)
            self.assertEqual(Student.objects.first().admission_number, 'RBAC-B-001')
        finally:
            reset_current_school_id(token)
