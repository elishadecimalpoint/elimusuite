from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school import funds
from school.finance_views import allocate_payment_oldest_first
from school.models import FeeCharge, FeeItem, FeeStructure, FeeStructureDeletion, FeeStructureLine, Payment
from school.tenant import set_current_school_id, reset_current_school_id
from fintech.models import MpesaConfig
from fintech.mpesa import match_student, record_transaction


class FeeRuleTests(Base):
    def setUp(self):
        super().setUp()
        self.token = set_current_school_id(self.school.pk)
        self.addCleanup(reset_current_school_id, self.token)

    def structure(self):
        s = FeeStructure.objects.create(name='T1', class_level=self.level, academic_year=self.term.academic_year, term=self.term)
        tuition = FeeItem.objects.create(name='Tuition')
        others = FeeItem.objects.get_or_create(name='Others')[0]
        FeeStructureLine.objects.create(structure=s, fee_item=tuition, amount=1000)
        line = FeeStructureLine.objects.create(structure=s, fee_item=others, amount=300, optional=True)
        return s, line

    def test_who_may_create_modify_and_delete(self):
        for name, role, may_create, may_modify in (('adm', 'school-admin', True, False), ('pri', 'principal', True, False),
                                                   ('bur', 'bursar', True, True), ('tea', 'teacher', False, False)):
            self.staff(name, role)
            self.assertEqual(self.client.get(reverse('fee_structure_create')).status_code, 200 if may_create else 403, role)
            s = FeeStructure.objects.create(name=name, class_level=self.level, academic_year=self.term.academic_year, term=self.term)
            self.assertEqual(self.client.get(reverse('fee_structure_edit', args=[s.pk])).status_code, 200 if may_modify else 403, role)
            r = self.client.post(reverse('fee_structure_delete', args=[s.pk]))
            self.assertEqual(r.status_code, 302 if may_modify else 403, role)

    def test_apply_optional_delete_keeps_pdf(self):
        self.staff('bur', 'bursar')
        s, line = self.structure()
        self.assertContains(self.client.get(reverse('fee_structure_detail', args=[s.pk])), 'Choose learners')
        self.client.post(reverse('fee_structure_apply', args=[s.pk]))
        billed = FeeCharge.objects.filter(structure=s)
        self.assertTrue(billed.exists())
        self.assertFalse(billed.filter(fee_item__name='Others').exists())
        student = billed.first().student
        self.assertEqual(self.client.get(reverse('fee_line_charge', args=[s.pk, line.pk])).status_code, 200)
        self.client.post(reverse('fee_line_charge', args=[s.pk, line.pk]), {'learner': [student.pk]})
        self.assertEqual(FeeCharge.objects.filter(fee_item__name='Others').count(), 1)
        total = FeeCharge.objects.count()
        self.client.post(reverse('fee_structure_delete', args=[s.pk]))
        record = FeeStructureDeletion.objects.get()
        self.assertGreater(record.learners, 0)
        self.assertTrue(bytes(record.pdf).startswith(b'%PDF'))
        self.assertEqual(FeeCharge.objects.count(), total)
        self.assertContains(self.client.get(reverse('fee_structure_list')), 'Deleted structures')
        self.assertEqual(self.client.get(reverse('fee_deletion_pdf', args=[record.pk]))['Content-Type'], 'application/pdf')

    def test_transport_is_a_separate_account(self):
        student = self.level.students.first()
        for name, amount in (('Tuition', 1000), ('Transport', 500)):
            FeeCharge.objects.create(student=student, academic_year=self.term.academic_year, term=self.term,
                                     fee_item=FeeItem.objects.get_or_create(name=name)[0], amount=amount)
        for number, fund, amount in (('R1', 'FEES', 1200), ('R2', 'TRANSPORT', 200)):
            p = Payment.objects.create(student=student, term=self.term, fund=fund, amount=amount, receipt_number=number,
                                       payment_date=timezone.localdate(), method='CASH')
            allocate_payment_oldest_first(p)
        a = funds.account(student)
        self.assertEqual(a['fees']['balance'], Decimal('-200'))
        self.assertEqual(a['transport']['balance'], Decimal('300'))
        self.assertEqual(match_student(f'T-{student.admission_number}'), student)
        self.assertEqual(match_student(f'O-{student.admission_number}'), student)

    def test_others_on_shared_or_own_paybill(self):
        student = self.level.students.first()
        FeeCharge.objects.create(student=student, academic_year=self.term.academic_year, term=self.term,
                                 fee_item=FeeItem.objects.get_or_create(name='Others')[0], amount=300)
        MpesaConfig.objects.create(shortcode='111111')
        record_transaction(trans_id='A1', amount=100, source='C2B', bill_ref=f'O-{student.admission_number}', shortcode='111111')
        MpesaConfig.objects.update(transport_shortcode='222222', others_shortcode='333333')
        record_transaction(trans_id='A2', amount=50, source='C2B', bill_ref=student.admission_number, shortcode='333333')
        a = funds.account(student)
        self.assertEqual(a['others']['balance'], Decimal('150'))
        self.assertEqual(a['fees']['paid'], Decimal('0'))
