"""Create a demo CBC school ("ElimuAcademy") with sample users, learners, marks, an online exam and report cards.

    python manage.py seed_demo            # creates demo data (refuses if the school exists)
    python manage.py seed_demo --password Secret123!

Never run this against a live school's database.
"""
import random
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from school.access_control import ensure_default_roles
from school.models import (
    SchoolProfile, SchoolMembership, SchoolRole, AcademicYear, Term, ClassLevel, Stream, Subject, Student,
    Guardian, StaffMember, Examination, Mark, AttendanceRecord,
)
from school.tenant import set_current_school_id, reset_current_school_id
from academics.models import OnlineExam, Question, ReportCard, ClassTeacher
from analytics.components import save_entry

FIRST = ['Neema', 'Tumaini', 'Imani', 'Baraka', 'Zuri', 'Jabali', 'Shani', 'Amani', 'Wema', 'Juma', 'Nuru', 'Bahati', 'Pendo', 'Furaha', 'Kito', 'Sifa']
LAST = ['Wafula', 'Nyambura', 'Koech', 'Onyango', 'Mwende', 'Kibet', 'Atieno', 'Ndung\'u', 'Jepchirchir', 'Makori', 'Wairimu', 'Odera']
STREAMS = ['Yellow', 'Blue']
SUBJECTS_BY_LEVEL = {
    'PP': [('LA', 'Language Activities'), ('MA', 'Mathematical Activities'), ('EA', 'Environmental Activities'), ('PA', 'Psychomotor and Creative Activities'), ('RE', 'Religious Education')],
    'PRIMARY': [('ENG', 'English'), ('KIS', 'Kiswahili'), ('MAT', 'Mathematics'), ('SCT', 'Science and Technology'), ('AGN', 'Agriculture and Nutrition'),
                ('SST', 'Social Studies'), ('CRE', 'CRE'), ('CAS', 'Creative Arts')],
    'JUNIOR': [('ENG', 'English'), ('KIS', 'Kiswahili'), ('MAT', 'Mathematics'), ('ISC', 'Integrated Science'), ('SST', 'Social Studies'),
               ('PTS', 'Pre-Technical Studies'), ('AGN', 'Agriculture and Nutrition'), ('CRE', 'CRE'), ('CAS', 'Creative Arts and Sports')],
}


class Command(BaseCommand):
    help = 'Create demo data for trying ElimuSuite (not for live schools).'

    def add_arguments(self, parser):
        parser.add_argument('--password', default='DemoPass!2026')

    @transaction.atomic
    def handle(self, *args, **opts):
        if SchoolProfile.objects.filter(name='ElimuAcademy').exists():
            raise CommandError('Demo school already exists.')
        pw = opts['password']
        User = get_user_model()
        school = SchoolProfile.objects.create(name='ElimuAcademy', status='ACTIVE', payment_status='VERIFIED',
                                              county='Nairobi County', knec_code='20400789', motto='Excellence through competence',
                                              head_teacher_name='Jane Mwangi', phone='0700 123 456', email='info@elimuacademy.ac.ke',
                                              address='P.O. Box 1234-00100, Nairobi', offers_primary=True, offers_junior=True, offers_senior=True)
        ensure_default_roles(school)
        token = set_current_school_id(school.pk)
        random.seed(7)
        try:
            year = AcademicYear.objects.create(name='2028', start_date=date(2028, 1, 1), end_date=date(2028, 12, 31), is_current=True)
            t1 = Term.objects.create(academic_year=year, name='Term 1', start_date=date(2028, 1, 5), end_date=date(2028, 4, 4), is_current=True)
            Term.objects.create(academic_year=year, name='Term 2', start_date=date(2028, 4, 26), end_date=date(2028, 8, 1))
            Term.objects.create(academic_year=year, name='Term 3', start_date=date(2028, 8, 24), end_date=date(2028, 10, 30))
            from school.cbc import ALL_GRADES, level_type_for
            levels = {}
            subject_cache = {}
            for grade in ALL_GRADES:  # PP1 … Grade 12, each with Yellow and Blue classes
                lvl = ClassLevel.objects.create(name=grade, level_type=level_type_for(grade))
                levels[grade] = lvl
                for colour in STREAMS:
                    Stream.objects.create(name=colour, class_level=lvl)
                for code, name in SUBJECTS_BY_LEVEL.get(lvl.level_type, []):
                    sub = subject_cache.get(name) or Subject.objects.create(name=name, code=code)
                    subject_cache[name] = sub
                    sub.class_level.add(lvl)
            g7 = levels['Grade 7']
            east, west = Stream.objects.get(class_level=g7, name='Yellow'), Stream.objects.get(class_level=g7, name='Blue')
            subjects = list(Subject.objects.filter(class_level=g7).order_by('code'))

            def staff_user(username, full, role, number):
                u = User.objects.create_user(username, password=pw, is_staff=True, first_name=full.split()[0], last_name=full.split()[-1])
                m = SchoolMembership.objects.create(school=school, user=u)
                m.roles.add(SchoolRole.objects.get(school=school, code=role))
                return StaffMember.objects.create(full_name=full, staff_number=number, role=role.replace('-', ' ').title(), user=u)

            staff_user('admin', 'John Mbugua', 'school-admin', 'TSC001')
            staff_user('principal', 'Jane Mwangi', 'principal', 'TSC002')
            staff_user('bursar', 'Peter Kariuki', 'bursar', 'STF003')
            staff_user('deputy', 'Samuel Odhiambo', 'deputy-principal', 'TSC005')
            staff_user('dos', 'Mercy Chepngeno', 'dos', 'TSC006')
            teacher = staff_user('teacher', 'Grace Wanjiku', 'teacher', 'TSC004')
            ClassTeacher.objects.create(stream=east, teacher=teacher)

            exam = Examination.objects.create(name='Opener Term 1', series='OPENER', academic_year=year, term=t1, class_level=g7, maximum_marks=100, date=date(2028, 1, 12))
            mid = Examination.objects.create(name='Mid-term Term 1', series='MIDTERM', academic_year=year, term=t1, class_level=g7, maximum_marks=50, date=date(2028, 2, 19),
                                             component_mode='BOTH', written_weight=70, project_weight=30, project_maximum=20)
            students = []
            n = 0
            for stream in (east, west):
                for i in range(10):
                    n += 1
                    st = Student.objects.create(admission_number=f'ADM/2026/{149 + n:04d}', first_name=FIRST[n % len(FIRST)],
                                                last_name=LAST[(n * 3) % len(LAST)], gender=random.choice(['M', 'F']),
                                                class_level=g7, stream=stream)
                    students.append(st)
            first = students[0]
            first.first_name, first.last_name, first.gender = 'Neema', 'Wafula', 'F'
            first.user = User.objects.create_user('learner', password=pw, first_name='Neema', last_name='Wafula')
            first.save()
            parent = Guardian.objects.create(full_name='Ruth Wafula', phone='+254700000001', relationship='Mother',
                                             user=User.objects.create_user('parent', password=pw, first_name='Ruth', last_name='Wafula'))
            first.guardians.add(parent)
            day = t1.start_date
            school_days = []
            while day <= date(2028, 3, 20):
                if day.weekday() < 5:
                    school_days.append(day)
                day += timedelta(days=1)
            for st in students:
                base = random.randint(45, 92)
                for sub in subjects:
                    Mark.objects.create(examination=exam, student=st, subject=sub, score=Decimal(max(5, min(100, base + random.randint(-15, 12)))))
                    w = Decimal(max(3, min(50, (base + random.randint(-15, 12)) // 2)))
                    pr = Decimal(max(4, min(20, (base + random.randint(-10, 15)) // 5)))
                    save_entry(mid, st, sub, w, pr)
                for d in school_days[:30]:
                    AttendanceRecord.objects.create(student=st, date=d, status='ABSENT' if random.random() < 0.06 else 'PRESENT')
                ReportCard.objects.create(student=st, term=t1, class_level=g7, stream=st.stream)

            # Finance: fees, receipts, expenses, a budget and some M-Pesa activity.
            from school.models import FeeItem, FeeCharge, Payment, Expense, LedgerAccount
            from school.management.commands.seed_finance_accounts import ACCOUNTS
            from fintech.views import IPSAS_STARTER_CHART
            from fintech.models import Budget, BudgetLine, FinancialPeriod, MpesaConfig
            from fintech import mpesa as mp
            for code, name, kind in list(ACCOUNTS) + IPSAS_STARTER_CHART:
                LedgerAccount.objects.get_or_create(code=code, defaults={'name': name, 'account_type': kind, 'system_account': True})
            tuition = FeeItem.objects.create(name='Tuition')
            activity = FeeItem.objects.create(name='Activity fee')
            for st in students:
                FeeCharge.objects.create(student=st, academic_year=year, term=t1, fee_item=tuition, amount=Decimal('12000'), due_date=date(2028, 1, 31))
                FeeCharge.objects.create(student=st, academic_year=year, term=t1, fee_item=activity, amount=Decimal('1500'), due_date=date(2028, 1, 31))
            from school.finance_views import make_receipt_number, allocate_payment_oldest_first
            for i, st in enumerate(students[:14]):
                p = Payment.objects.create(student=st, term=t1, receipt_number=make_receipt_number(), amount=Decimal(random.choice([5000, 8000, 10000, 13500, 15000])),
                                           payment_date=date(2028, 1, 8) + timedelta(days=i), method=random.choice(['MPESA', 'BANK', 'CASH']), reference=f'DEMO{i:03d}')
                allocate_payment_oldest_first(p)
            for cat, desc, amt, m in [('Salaries', 'BOM staff wages – January', 42000, 'BANK'), ('Utilities', 'Electricity and water', 6800, 'MPESA'),
                                      ('Stationery', 'Exercise books and chalk', 9500, 'CASH'), ('Repairs', 'Classroom door repairs', 4200, 'CASH'),
                                      ('Food', 'Lunch programme supplies', 18000, 'BANK')]:
                Expense.objects.create(category=cat, description=desc, amount=Decimal(amt), payment_method=m, date=date(2028, 1, 28))
            FinancialPeriod.objects.create(name='FY 2028', start_date=date(2028, 1, 1), end_date=date(2028, 12, 31))
            budget = Budget.objects.create(name='Budget 2026–2028 (demo)', start_date=date(2026, 1, 1), end_date=date(2028, 12, 31), status='APPROVED')
            for code, amt in [('4000', 300000), ('5000', 120000), ('5100', 30000), ('5200', 20000), ('5300', 15000), ('5600', 40000)]:
                BudgetLine.objects.create(budget=budget, account=LedgerAccount.objects.get(code=code), original_amount=Decimal(amt))
            MpesaConfig.objects.create(shortcode='174379', environment='sandbox', active=True)
            mp.record_transaction(trans_id='SBX0DEMO01', amount=4000, source='C2B', bill_ref='ADM/2026/0152', payer_name='JOHN KAMAU', msisdn='2547XXXXX801')
            mp.record_transaction(trans_id='SBX0DEMO02', amount=2500, source='C2B', bill_ref='fees', payer_name='ANNE WAMBUI', msisdn='2547XXXXX332')

            maths = next(s for s in subjects if s.name == 'Mathematics')
            oe = OnlineExam.objects.create(title='Sample: Mathematics check', class_level=g7, subject=maths, term=t1, time_allowed=40,
                                           is_practice=True, status='OPEN', learning_outcome='Place value and rounding of whole numbers')
            qs = [
                ('SINGLE', 'What is the place value of 6 in 3,694,205?', ['Thousands', 'Ten thousands', 'Hundred thousands', 'Millions'], [2]),
                ('SINGLE', 'Round 47,862 to the nearest thousand.', ['47,000', '48,000', '47,900', '50,000'], [1]),
                ('TRUE_FALSE', '0.5 is the same as one half.', ['True', 'False'], [0]),
                ('NUMBER', 'What is 125 × 8?', [], [1000]),
                ('MULTI', 'Which of these are prime numbers?', ['2', '9', '11', '15'], [0, 2]),
                ('SHORT', 'Write 1,000,000 in words.', [], ['one million']),
                ('SINGLE', 'Which is the largest?', ['0.7', '0.65', '0.07', '0.605'], [0]),
                ('ESSAY', 'Explain, with an example, how to round a number to the nearest hundred.', [], []),
            ]
            for i, (kind, text, opts, correct) in enumerate(qs, start=1):
                Question.objects.create(exam=oe, order=i, kind=kind, text=text, options=opts, correct=correct, marks=Decimal('2') if kind == 'ESSAY' else Decimal('1'))
            # a few absent learners in the opener
            for st in students[5:7]:
                Mark.objects.filter(examination=exam, student=st, subject=subjects[2]).update(score=Decimal('0'), status='X', remarks='Absent')
            self._seed_ipsas(school)
        finally:
            reset_current_school_id(token)
        self.stdout.write(self.style.SUCCESS(
            f'Demo school created. Sign in as admin / principal / deputy / dos / bursar / teacher / learner / parent with password "{pw}".'))

    def _seed_ipsas(self, school):
        """Fixed assets, grants and reporting settings so the IPSAS annual report has content."""
        from datetime import date as _d
        from fintech import assets as svc
        from fintech.models import FixedAsset, GrantReceipt
        rs = svc.settings_for(school)
        rs.principal_name, rs.board_chair_name, rs.bursar_name = 'Mrs. Grace Wanjiku', 'Mr. Peter Kiprono', 'Mr. Daniel Otieno'
        rs.bankers = 'Kenya Commercial Bank, Nakuru Branch\nEquity Bank, Nakuru West Branch'
        rs.save()
        today = timezone.localdate()
        fy_start, _ = rs.fiscal_year(today)
        prior = fy_start.replace(year=fy_start.year - 1)
        from school.gl_services import _post, account, account_for_cash
        _post('OPENING', 'OB-BANK', prior, 'Opening bank balance brought forward',
              [(account_for_cash('BANK'), Decimal('14500000'), Decimal('0'), 'Balance b/f'),
               (account('3000', 'Accumulated school funds', 'EQUITY'), Decimal('0'), Decimal('14500000'), 'Balance b/f')])
        for tag, desc, cat, cost, funding, when in [
            ('LND-001', 'School land, 12 acres (title NAKURU/MUNICIPALITY/1123)', 'LAND', '18000000', 'OPENING', prior),
            ('BLD-001', 'Tuition block A (8 classrooms)', 'BUILDINGS', '24000000', 'OPENING', prior),
            ('BLD-002', 'Science laboratory', 'BUILDINGS', '9500000', 'DONATED', prior),
            ('VEH-001', 'School bus KDA 123X (62-seater)', 'VEHICLES', '6800000', 'BANK', prior),
            ('ICT-001', 'Computer lab: 40 desktops', 'ICT', '2400000', 'BANK', fy_start),
            ('FUR-001', 'Classroom desks and chairs (200 sets)', 'FURNITURE', '1300000', 'BANK', fy_start),
            ('EQP-001', 'Kitchen energy-saving jikos', 'EQUIPMENT', '650000', 'PAYABLE', fy_start)]:
            a = FixedAsset.objects.create(tag=tag, description=desc, category=cat, cost=Decimal(cost), funding=funding, acquisition_date=when,
                                          useful_life_years=FixedAsset.DEFAULT_LIFE[cat], location='Main campus')
            svc.post_acquisition(a)
        svc.run_depreciation(fy_start - timedelta(days=1))
        svc.run_depreciation(today)
        for when, typ, grantor, amount, cond in [
            (prior.replace(month=9, day=5), 'CAPITATION', 'Ministry of Education (FDSE capitation)', '4200000', False),
            (fy_start.replace(month=8, day=12), 'CAPITATION', 'Ministry of Education (FDSE capitation T1)', '2100000', False),
            (fy_start.replace(month=10, day=3), 'INFRASTRUCTURE', 'Ministry of Education (infrastructure: 2 classrooms)', '3000000', True),
            (fy_start.replace(month=9, day=20), 'BURSARY', 'NG-CDF Nakuru Town East bursaries', '350000', False)]:
            if when <= today:
                g = GrantReceipt.objects.create(date=when, grantor_type=typ, grantor=grantor, amount=Decimal(amount), conditional=cond,
                                                conditions='Construction of two classrooms to slab level' if cond else '')
                svc.post_grant(g)
