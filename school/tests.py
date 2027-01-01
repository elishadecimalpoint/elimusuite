from datetime import date
from decimal import Decimal
from django.db.models import Sum
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from .models import ClassLevel, Student, FeeItem


def assign_test_school_role(user, role_code='school-admin', school=None):
    """Give tests an explicit school membership under the new RBAC model."""
    from .models import SchoolProfile, SchoolRole, SchoolMembership
    from .access_control import ensure_default_roles, STAFF_ROLE_CODES
    school = school or SchoolProfile.objects.order_by('id').first()
    if school is None:
        school = SchoolProfile.objects.create(name='Test School', status='ACTIVE')
    ensure_default_roles(school)
    membership, _ = SchoolMembership.objects.get_or_create(school=school, user=user, defaults={'is_active': True})
    membership.is_active = True
    membership.roles.set([SchoolRole.objects.get(school=school, code=role_code)])
    membership.save(update_fields=['is_active', 'updated_at'])
    if not user.is_superuser:
        user.is_staff = role_code in STAFF_ROLE_CODES
        user.save(update_fields=['is_staff'])
    return membership

class HealthCheckTests(TestCase):
    def test_health_endpoint(self):
        response = self.client.get(reverse('health_check'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')

class StudentManagementTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='schooladmin', password='TestPassword123!', is_staff=True)
        assign_test_school_role(self.user, 'school-admin')
        self.client.force_login(self.user)
        self.level = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
        self.student = Student.objects.create(
            admission_number='MG/2026/001', first_name='Amina', last_name='Kiptoo',
            gender='F', class_level=self.level, admission_date=date(2026, 1, 12), status='ACTIVE'
        )

    def test_student_directory_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse('student_list'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_student_directory_shows_record(self):
        response = self.client.get(reverse('student_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Amina Kiptoo')
        self.assertContains(response, 'MG/2026/001')

    def test_student_detail_shows_class(self):
        response = self.client.get(reverse('student_detail', args=[self.student.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Grade 7')

    def test_student_search(self):
        response = self.client.get(reverse('student_list'), {'q': 'MG/2026/001'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Amina Kiptoo')

    def test_excel_import_is_available_inside_students_module(self):
        response = self.client.get(reverse('student_list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('student_import'))
        self.assertContains(response, 'Add learners from Excel')

class GuardianAndPromotionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='registrar', password='TestPassword123!', is_staff=True)
        assign_test_school_role(self.user, 'school-admin')
        self.client.force_login(self.user)
        self.grade7 = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
        self.grade8 = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
        from .models import Stream, Guardian
        self.stream_a = Stream.objects.create(name='A', class_level=self.grade7)
        self.student = Student.objects.create(admission_number='TEST/001', first_name='Amina', last_name='Kiptoo', class_level=self.grade7, stream=self.stream_a)
        self.Guardian = Guardian

    def test_guardian_can_be_registered_and_viewed(self):
        response = self.client.post(reverse('guardian_create'), {'full_name':'Jane Kiptoo','relationship':'Mother','phone':'0712345678','email':'jane@example.com','address':'Bomet'})
        self.assertEqual(response.status_code, 302)
        guardian = self.Guardian.objects.get(phone='0712345678')
        self.assertEqual(self.client.get(reverse('guardian_detail', args=[guardian.pk])).status_code, 200)

    def test_student_admission_record_is_printable_page(self):
        response = self.client.get(reverse('student_print_admission', args=[self.student.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Student Admission Record')
        self.assertContains(response, 'TEST/001')

    def test_excel_template_download(self):
        response = self.client.get(reverse('student_import_template'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'])

    def test_student_promotion_records_previous_and_new_class(self):
        response = self.client.post(reverse('student_promotion'), {
            'students':[str(self.student.pk)], 'to_class':str(self.grade8.pk), 'to_stream':'',
            'effective_date':'2026-10-18', 'academic_year':'', 'notes':'End of year promotion'
        })
        self.assertEqual(response.status_code, 302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.class_level, self.grade8)
        from .models import StudentPromotion
        record = StudentPromotion.objects.get(student=self.student)
        self.assertEqual(record.from_class, self.grade7)
        self.assertEqual(record.to_class, self.grade8)


class ProgressionAndRegisterTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='headteacher', password='TestPassword123!', is_staff=True)
        assign_test_school_role(self.user, 'school-admin')
        self.client.force_login(self.user)
        from .models import Stream, ClassProgressionRule
        self.grade7 = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
        self.grade8 = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
        self.stream = Stream.objects.create(name='A', class_level=self.grade7)
        self.student1 = Student.objects.create(admission_number='REG/001', first_name='Brian', last_name='Kiptoo', class_level=self.grade7, stream=self.stream)
        self.student2 = Student.objects.create(admission_number='REG/002', first_name='Lilian', last_name='Chebet', class_level=self.grade7, stream=self.stream)
        self.rule = ClassProgressionRule.objects.create(from_class=self.grade7, to_class=self.grade8, active=True)

    def test_progression_rule_prefills_destination_and_filters_source_class(self):
        response = self.client.get(reverse('student_promotion'), {'current_class': self.grade7.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Grade 7 → Grade 8')
        self.assertContains(response, 'Brian Kiptoo')
        self.assertContains(response, 'Lilian Chebet')

    def test_bulk_promotion_by_current_class(self):
        response = self.client.post(reverse('student_promotion'), {
            'current_class': str(self.grade7.pk), 'students': [str(self.student1.pk), str(self.student2.pk)],
            'to_class': str(self.grade8.pk), 'to_stream': '', 'effective_date': '2026-10-18', 'academic_year': '', 'notes': 'Configured class progression'
        })
        self.assertEqual(response.status_code, 302)
        self.student1.refresh_from_db(); self.student2.refresh_from_db()
        self.assertEqual(self.student1.class_level, self.grade8)
        self.assertEqual(self.student2.class_level, self.grade8)

    def test_admission_register_and_csv_export(self):
        response = self.client.get(reverse('admission_register'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'STUDENT ADMISSION REGISTER')
        csv_response = self.client.get(reverse('admission_register'), {'format': 'csv'})
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn('text/csv', csv_response['Content-Type'])
        self.assertIn(b'REG/001', csv_response.content)

    def test_blank_admission_number_is_generated_on_registration(self):
        response = self.client.post(reverse('student_create'), {
            'admission_number': '', 'first_name': 'Generated', 'middle_name': '', 'last_name': 'Number',
            'date_of_birth': '', 'gender': 'F', 'admission_date': '2026-10-18',
            'class_level': str(self.grade7.pk), 'stream': str(self.stream.pk), 'status': 'ACTIVE', 'guardians': [], 'notes': ''
        })
        self.assertEqual(response.status_code, 302)
        student = Student.objects.get(first_name='Generated')
        self.assertTrue(student.admission_number.startswith(f'SCH/{date.today().year}/'))

class FinanceWorkflowTests(TestCase):
    def setUp(self):
        from .models import AcademicYear, Term, FeeItem, FeeCharge
        self.user = get_user_model().objects.create_user(username='bursar', password='FinanceTest123!')
        assign_test_school_role(self.user, 'bursar')
        self.client.force_login(self.user)
        self.level = ClassLevel.objects.create(name='Form 1', level_type='SENIOR')
        self.year = AcademicYear.objects.create(name='2026', start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), is_current=True)
        self.term = Term.objects.create(academic_year=self.year, name='Term 1', start_date=date(2026, 1, 1), end_date=date(2026, 4, 30), is_current=True)
        self.item = FeeItem.objects.create(name='Tuition')
        self.student = Student.objects.create(admission_number='FIN/001', first_name='Jane', last_name='Kiptoo', class_level=self.level, admission_date=date(2026, 1, 5), status='ACTIVE')
        self.charge = FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=self.item, amount='1000.00', due_date=date(2026, 2, 1))

    def test_payment_creates_receipt_and_allocates_to_charge(self):
        from .models import Payment, PaymentAllocation
        response = self.client.post(reverse('payment_create'), {
            'student': str(self.student.pk), 'term': str(self.term.pk), 'amount': '600.00',
            'payment_date': '2026-02-01', 'method': 'MPESA', 'reference': 'QWE123456', 'notes': ''
        })
        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get(student=self.student)
        self.assertTrue(payment.receipt_number.startswith(f'RCT/{date.today().year}/'))
        self.assertEqual(PaymentAllocation.objects.filter(payment=payment).aggregate(v=Sum('amount'))['v'], Decimal('600.00'))
        self.assertEqual(self.client.get(reverse('payment_receipt', args=[payment.pk])).status_code, 200)

    def test_student_statement_and_arrears_report(self):
        from .models import Payment, PaymentAllocation
        payment = Payment.objects.create(student=self.student, term=self.term, receipt_number='RCT/2026/TEST', amount='300.00', payment_date=date(2026, 2, 1), method='CASH')
        PaymentAllocation.objects.create(payment=payment, charge=self.charge, amount='300.00')
        statement = self.client.get(reverse('student_statement', args=[self.student.pk]))
        self.assertEqual(statement.status_code, 200)
        self.assertContains(statement, 'KSh 700.00')
        arrears = self.client.get(reverse('arrears_report'))
        self.assertEqual(arrears.status_code, 200)
        self.assertContains(arrears, '700.00')

    def test_finance_dashboard_and_reconciliation_render(self):
        self.assertEqual(self.client.get(reverse('finance_dashboard')).status_code, 200)
        response = self.client.get(reverse('finance_reconciliation'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Gross receipts')

    def test_fee_structure_applies_once_to_active_class_students(self):
        from .models import FeeStructure, FeeStructureLine, FeeCharge
        structure = FeeStructure.objects.create(name='Form 1 Term 1', class_level=self.level, academic_year=self.year, term=self.term)
        other_item = FeeItem.objects.create(name='Activity')
        FeeStructureLine.objects.create(structure=structure, fee_item=other_item, amount='250.00')
        response = self.client.post(reverse('fee_structure_apply', args=[structure.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(FeeCharge.objects.filter(student=self.student, fee_item=other_item, amount='250.00').exists())
        response = self.client.post(reverse('fee_structure_apply', args=[structure.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(FeeCharge.objects.filter(student=self.student, fee_item=other_item).count(), 1)

    def test_bursar_can_record_expense_and_cashbook_lists_it(self):
        response = self.client.post(reverse('expense_create'), {
            'date': '2026-02-03', 'category': 'Utilities', 'description': 'Electricity token',
            'amount': '2500.00', 'reference': 'TOK-123'
        })
        self.assertEqual(response.status_code, 302)
        cashbook_response = self.client.get(reverse('cashbook'))
        self.assertEqual(cashbook_response.status_code, 200)
        self.assertContains(cashbook_response, 'Electricity token')
        self.assertContains(cashbook_response, '2500.00')

    def test_only_finance_manager_can_reverse_receipt(self):
        from .models import Payment
        payment = Payment.objects.create(student=self.student, term=self.term, receipt_number='RCT/2026/REV1', amount='100.00', payment_date=date(2026, 2, 1), method='CASH')
        url = reverse('payment_reverse', args=[payment.pk])
        principal = get_user_model().objects.create_user(username='principal_readonly', password='FinanceTest123!')
        assign_test_school_role(principal, 'principal')
        self.client.force_login(principal)
        denied = self.client.post(url, {'reason': 'Wrong amount entered on receipt'})
        self.assertEqual(denied.status_code, 403)
        self.client.force_login(self.user)
        accepted = self.client.post(url, {'reason': 'Wrong amount entered on receipt'})
        self.assertEqual(accepted.status_code, 302)
        payment.refresh_from_db()
        self.assertEqual(payment.status, 'REVERSED')
        self.assertEqual(payment.reversal_reason, 'Wrong amount entered on receipt')

    def test_cashbook_adjustment_requires_finance_manage_permission(self):
        principal = get_user_model().objects.create_user(username='principal_cashbook', password='FinanceTest123!')
        assign_test_school_role(principal, 'principal')
        self.client.force_login(principal)
        url = reverse('cashbook_adjustment_create')
        response = self.client.post(url, {'date':'2026-01-01','direction':'IN','description':'Opening float adjustment','amount':'500.00','reference':'OPEN-1'})
        self.assertEqual(response.status_code, 403)


class OperationalModuleTests(TestCase):
    """Regression tests for the new staff, stream, library and timetable screens."""
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='operations_admin', password='TestPassword123!', is_staff=True
        )
        assign_test_school_role(self.user, 'school-admin')
        self.client.force_login(self.user)
        self.level = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
        self.student = Student.objects.create(
            admission_number='OPS/001', first_name='Amina', last_name='Kiptoo',
            class_level=self.level, status='ACTIVE', admission_date=date(2026, 1, 12),
        )

    def test_stream_options_returns_only_selected_grades_streams(self):
        from .models import Stream
        grade8 = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
        stream_a = Stream.objects.create(name='A', class_level=self.level)
        Stream.objects.create(name='B', class_level=grade8)
        response = self.client.get('/streams/options/', {'class_level': self.level.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['id'] for row in response.json()['streams']], [stream_a.pk])

    def test_library_issue_updates_copy_and_return_releases_it(self):
        from .models import Book, BookCopy, Loan
        from django.utils import timezone
        book = Book.objects.create(title='Mathematics for Grade 7', author='esedu Test')
        copy = BookCopy.objects.create(book=book, accession_number='LIB-0001')
        response = self.client.post('/library/loans/issue/', {
            'copy': str(copy.pk), 'student': str(self.student.pk),
            'issued_at': '2026-10-28', 'due_date': '2026-11-04', 'notes': '',
        })
        self.assertEqual(response.status_code, 302)
        copy.refresh_from_db()
        self.assertEqual(copy.status, 'BORROWED')
        loan = Loan.objects.get(copy=copy, returned_at__isnull=True)
        response = self.client.post(f'/library/loans/{loan.pk}/return/', {'fine_amount': '0.00'})
        self.assertEqual(response.status_code, 302)
        copy.refresh_from_db(); loan.refresh_from_db()
        self.assertEqual(copy.status, 'AVAILABLE')
        self.assertEqual(loan.returned_at, timezone.localdate())

    def test_timetable_rejects_teacher_overlap(self):
        from datetime import time
        from .models import Subject, StaffMember, Lesson
        subject = Subject.objects.create(name='Mathematics', code='MATH')
        subject.class_level.add(self.level)
        teacher = StaffMember.objects.create(full_name='Test Teacher', staff_number='TST-001', role='Teacher', active=True)
        Lesson.objects.create(
            class_level=self.level, subject=subject, teacher=teacher, day=0,
            start_time=time(8, 0), end_time=time(9, 0), room='Room 1',
        )
        response = self.client.post('/timetable/new/', {
            'class_level': str(self.level.pk), 'stream': '', 'subject': str(subject.pk),
            'teacher': str(teacher.pk), 'day': '0', 'start_time': '08:30',
            'end_time': '09:30', 'room': 'Room 2',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Lesson.objects.count(), 1)
        self.assertContains(response, 'already has a lesson')

    def test_staff_and_academic_setup_pages_render_for_staff(self):
        self.assertEqual(self.client.get('/staff/').status_code, 200)
        self.assertEqual(self.client.get('/academic/').status_code, 200)
        self.assertEqual(self.client.get('/library/').status_code, 200)

    def test_academic_class_choices_follow_school_type(self):
        from .models import SchoolProfile
        from .operations_forms import ClassLevelForm
        senior = SchoolProfile.objects.create(name='Senior Test School', school_type='SENIOR')
        from .tenant import set_current_school_id, reset_current_school_id
        token = set_current_school_id(senior.pk)
        try:
            form = ClassLevelForm()
        finally:
            reset_current_school_id(token)
        choices = {value for value, _label in form.fields['name'].choices}
        self.assertIn('Grade 10', choices)
        self.assertIn('Grade 12', choices)
        self.assertNotIn('Grade 9', choices)


class CBCAssessmentConfigurationTests(TestCase):
    def test_assessment_types_are_competency_based(self):
        from .models import Examination
        labels = ' '.join(label for _, label in Examination.ASSESSMENT_TYPE_CHOICES).lower()
        self.assertIn('continuous assessment', labels)
        self.assertIn('school-based assessment', labels)
        self.assertIn('practical', labels)
        self.assertIn('project', labels)

    def test_assessments_support_one_score_or_paper_scores(self):
        from .models import Examination
        choices = dict(Examination.SCORING_MODE_CHOICES)
        self.assertIn('OVERALL', choices)
        self.assertIn('PAPERS', choices)
        self.assertIn('one overall score', choices['OVERALL'].lower())
        self.assertIn('paper-by-paper', choices['PAPERS'].lower())


class MobileAppEndpointTests(TestCase):
    def test_pwa_manifest_service_worker_and_assetlinks_are_public(self):
        import json, os
        from unittest import mock
        manifest = self.client.get('/manifest.webmanifest')
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(json.loads(manifest.content)['display'], 'standalone')
        sw = self.client.get('/sw.js')
        self.assertEqual(sw['Service-Worker-Allowed'], '/')
        body = sw.content.decode()
        self.assertNotIn('elimusuite-v4', body)                    # the old cache, which held out-of-date stylesheets, is discarded
        self.assertIn("cache: 'no-cache'", body)                  # static files are fetched fresh, never served only from the device
        self.assertNotIn('hit || fetch', body)
        self.assertEqual(json.loads(self.client.get('/.well-known/assetlinks.json').content), [])
        with mock.patch.dict(os.environ, {'ANDROID_CERT_SHA256': 'AB:CD'}):
            data = json.loads(self.client.get('/.well-known/assetlinks.json').content)
        self.assertEqual(data[0]['target']['package_name'], 'ke.elimusuite.app')


class StudentExcelImportTests(TestCase):
    def setUp(self):
        from .models import Stream, SchoolProfile
        self.user = get_user_model().objects.create_user(username='importer', password='TestPassword123!', is_staff=True)
        assign_test_school_role(self.user, 'school-admin')
        self.client.force_login(self.user)
        self.grade7 = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
        self.stream = Stream.objects.create(name='A', class_level=self.grade7)
        Student.objects.create(admission_number='OLD/001', first_name='Existing', last_name='Learner', class_level=self.grade7)

    def _workbook(self, rows, headers=None):
        from io import BytesIO
        from openpyxl import Workbook
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .views import IMPORT_COLUMNS, IMPORT_REQUIRED_COLUMNS
        wb = Workbook(); ws = wb.active; ws.title = 'Learners'
        ws.append(headers or [c + (' *' if c in IMPORT_REQUIRED_COLUMNS else '') for c in IMPORT_COLUMNS])
        for r in rows:
            ws.append([r.get(c, '') for c in IMPORT_COLUMNS])
        buf = BytesIO(); wb.save(buf)
        return SimpleUploadedFile('learners.xlsx', buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    def test_register_form_has_add_from_excel_button(self):
        response = self.client.get(reverse('student_create'))
        self.assertContains(response, reverse('student_import'))
        self.assertContains(response, 'Add from Excel')

    def test_template_marks_required_columns_and_lists_classes(self):
        from io import BytesIO
        from openpyxl import load_workbook
        response = self.client.get(reverse('student_import_template'))
        wb = load_workbook(BytesIO(response.content))
        headers = [c.value for c in wb['Learners'][1]]
        self.assertIn('admission_number *', headers)
        self.assertIn('first_name *', headers)
        self.assertIn('middle_name', headers)
        self.assertTrue(all(c.value is None for c in wb['Learners'][2]))  # no sample row that could be imported by mistake
        values = [c.value for row in wb['Instructions'].iter_rows() for c in row]
        self.assertIn('Grade 7', values)

    def test_admission_number_is_compulsory(self):
        upload = self._workbook([{'first_name': 'Amina', 'last_name': 'Kiptoo', 'class_name': 'Grade 7'}])
        response = self.client.post(reverse('student_import'), {'workbook': upload})
        self.assertContains(response, 'admission_number is required')
        self.assertFalse(Student.objects.filter(first_name='Amina').exists())

    def test_check_then_confirm_without_reupload(self):
        upload = self._workbook([
            {'admission_number': '2026/010', 'first_name': 'Amina', 'last_name': 'Kiptoo', 'class_name': 'grade 7', 'stream_name': 'a', 'gender': 'Female',
             'guardian_name': 'Jane Kiptoo', 'guardian_phone': '712345678'},
            {'admission_number': 1011, 'first_name': 'Brian', 'last_name': 'Kiptoo', 'class_name': 'Grade 7', 'guardian_name': 'Jane Kiptoo', 'guardian_phone': '0712345678'},
        ])
        response = self.client.post(reverse('student_import'), {'workbook': upload})
        self.assertContains(response, 'All 2 rows are ready')
        self.assertEqual(Student.objects.count(), 1)
        response = self.client.post(reverse('student_import'), {'confirm_import': '1'})
        self.assertRedirects(response, reverse('student_list'))
        amina = Student.objects.get(admission_number='2026/010')
        brian = Student.objects.get(admission_number='1011')
        self.assertEqual(amina.stream, self.stream); self.assertEqual(amina.gender, 'F')
        self.assertEqual(list(amina.guardians.all()), list(brian.guardians.all()))  # siblings share one parent
        self.assertEqual(amina.guardians.get().phone, '0712345678')

    def test_duplicate_admission_blocks_whole_import(self):
        upload = self._workbook([
            {'admission_number': 'OLD/001', 'first_name': 'X', 'last_name': 'Y', 'class_name': 'Grade 7'},
            {'admission_number': 'NEW/1', 'first_name': 'A', 'last_name': 'B', 'class_name': 'Grade 7'},
            {'admission_number': 'new/1', 'first_name': 'C', 'last_name': 'D', 'class_name': 'Grade 7'},
        ])
        response = self.client.post(reverse('student_import'), {'workbook': upload})
        self.assertContains(response, 'already exists')
        self.assertContains(response, 'duplicated in this file')
        self.client.post(reverse('student_import'), {'confirm_import': '1'})
        self.assertEqual(Student.objects.count(), 1)
