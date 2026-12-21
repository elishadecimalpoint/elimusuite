"""Pages that list real data (not empty tables) must never show raw, escaped HTML such as '&lt;span class=...'."""
import re
from datetime import time, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from academics.models import Strand, SubStrand
from academics.tests import Base
from school.models import (Vehicle, Expense, VehicleIncome, StaffMember, Lesson, FeeItem, FeeCharge, AuditEvent)
from school.tenant import set_current_school_id, reset_current_school_id
from families.models import MeetingSession, MeetingSlot, Survey, SurveyQuestion, ConsentForm, ConsentResponse
from finplus.models import PaymentPlan, PlanInstalment, Fund, FundTransaction, Lease, LeaseLine
from governance.models import AppraisalCycle, Appraisal, DataRequest
from teaching.models import BankComment, Badge, BadgeAward, PackagedLesson, PackagedLessonItem, TutorChat, TutorMessage, CoverageRecord

ESCAPED = re.compile(r'&lt;(span|a |form|button|input|select|div|td|tr|br)')


class EscapedMarkupTests(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)
        today = timezone.localdate()
        teacher = StaffMember.objects.create(full_name='Ms Chebet', staff_number='T9', role='Teacher')
        bus = Vehicle.objects.create(registration='KDA 123A', capacity=60, vehicle_type='BUS', insurance_expiry=today - timedelta(days=3))
        lorry = Vehicle.objects.create(registration='KCB 456B', capacity=2, vehicle_type='PICKUP', earns_income=True)
        Expense.objects.create(date=today, category='Vehicle fuel', description='Diesel', amount=Decimal('5000'), vehicle=bus, vehicle_cost_type='FUEL', litres=Decimal('40'), odometer_km=1000)
        VehicleIncome.objects.create(vehicle=lorry, description='Maize', amount=Decimal('3000'))
        sess = MeetingSession.objects.create(title='Parents day', date=today + timedelta(days=2), start_time=time(9), end_time=time(10), slot_minutes=15)
        for i in range(2):
            MeetingSlot.objects.create(session=sess, teacher=teacher, starts_at=timezone.now() + timedelta(days=2, minutes=15 * i), ends_at=timezone.now() + timedelta(days=2, minutes=15 * i + 15),
                                       status='BOOKED' if i == 0 else 'FREE', student=self.student if i == 0 else None)
        sv = Survey.objects.create(title='Lunch', audience='PARENTS', status='OPEN')
        SurveyQuestion.objects.create(survey=sv, text='Rate', kind='RATING')
        c = ConsentForm.objects.create(title='Trip', body='x', status='OPEN')
        ConsentResponse.objects.create(form=c, student=self.student, decision='YES', signed_name='Mary')
        BankComment.objects.create(kind='CLASS_TEACHER', band='EE', text='{name} is great')
        b = Badge.objects.create(name='Helper')
        BadgeAward.objects.create(badge=b, student=self.student, reason='Kind')
        pl = PackagedLesson.objects.create(title='Fractions', subject=self.maths, class_level=self.level, status='PUBLISHED')
        PackagedLessonItem.objects.create(lesson=pl, kind='NOTES', title='Read', body='Notes', order=1)
        chat = TutorChat.objects.create(student=self.student, title='help', flagged=True)
        TutorMessage.objects.create(chat=chat, text='hi')
        st = Strand.objects.create(subject=self.maths, class_level=self.level, name='Numbers')
        ss = SubStrand.objects.create(strand=st, name='Whole', suggested_lessons=5)
        CoverageRecord.objects.create(sub_strand=ss, class_level=self.level, term=self.term, status='COVERED')
        item = FeeItem.objects.create(name='Tuition')
        FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('9000'), due_date=today - timedelta(days=40))
        plan = PaymentPlan.objects.create(student=self.student, start_date=today - timedelta(days=1), total_amount=Decimal('9000'), instalments=3)
        for n in range(3):
            PlanInstalment.objects.create(plan=plan, number=n + 1, due_date=today + timedelta(days=30 * n), amount=Decimal('3000'))
        f = Fund.objects.create(name='Development', restricted=True)
        FundTransaction.objects.create(fund=f, kind='IN', amount=Decimal('1000'), description='Gift')
        l = Lease.objects.create(asset='Canteen', counterparty='Mama', start_date=today - timedelta(days=60), end_date=today + timedelta(days=60), payment=Decimal('8000'), role='LESSOR')
        LeaseLine.objects.create(lease=l, number=1, due_date=today - timedelta(days=30), payment=Decimal('8000'))
        cyc = AppraisalCycle.objects.create(name='T1', start_date=today, end_date=today + timedelta(days=90))
        Appraisal.objects.create(cycle=cyc, staff=teacher)
        DataRequest.objects.create(requester_name='Mary', student=self.student, due_on=today - timedelta(days=1))
        AuditEvent.objects.create(action='X', details='y')
        self.lesson = Lesson.objects.create(class_level=self.level, stream=self.stream, subject=self.maths, teacher=teacher, day=today.weekday(), start_time=time(8), end_time=time(8, 40))
        self.ids = dict(vehicle=bus.pk, session=sess.pk, survey=sv.pk, consent=c.pk, lesson=pl.pk, chat=chat.pk, plan=plan.pk, fund=f.pk, lease=l.pk, cycle=cyc.pk, request=DataRequest.objects.get().pk)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def scan(self, names):
        i = self.ids
        urls = {
            'fleet_vehicle_detail': [i['vehicle']], 'meeting_detail': [i['session']], 'survey_detail': [i['survey']], 'consent_detail': [i['consent']],
            'packaged_lesson': [i['lesson']], 'tutor_chat_staff': [i['chat']], 'payment_plan_detail': [i['plan']], 'fund_detail': [i['fund']], 'lease_detail': [i['lease']],
            'appraisal_cycle': [i['cycle']], 'data_request_detail': [i['request']],
        }
        for name in names:
            r = self.client.get(reverse(name, args=urls.get(name, [])), follow=True)
            self.assertEqual(r.status_code, 200, name)
            html = r.content.decode()
            bad = ESCAPED.search(html)
            self.assertIsNone(bad, f'{name} shows escaped markup near: {html[bad.start() - 60:bad.start() + 80] if bad else ""}')

    def test_school_pages_with_data(self):
        self.staff('esc_admin', 'school-admin')
        self.scan(['meetings_home', 'meeting_detail', 'surveys_home', 'survey_detail', 'consents_home', 'consent_detail', 'comment_bank', 'badges_home', 'badge_awards', 'packaged_lessons',
                   'packaged_lesson', 'learning_tools', 'tutor_chats', 'tutor_chat_staff', 'coverage_overview', 'lesson_attendance_home', 'lesson_attendance_report', 'appraisals_home',
                   'appraisal_cycle', 'data_requests', 'data_request_detail', 'activity_log'])

    def test_finance_pages_with_data(self):
        self.staff('esc_bursar', 'bursar')
        self.scan(['fleet_home', 'fleet_costs', 'fleet_income_list', 'fleet_vehicle_detail', 'overdue_fees', 'payment_plans', 'payment_plan_detail', 'funds_home', 'fund_detail',
                   'leases_home', 'lease_detail', 'expense_list'])

    def test_portal_pages_with_data(self):
        self.client.force_login(self.parent_user)
        self.scan(['portal_meetings', 'portal_surveys', 'portal_consents', 'portal_lessons', 'portal_badges', 'portal_tools', 'portal_tutor'])
