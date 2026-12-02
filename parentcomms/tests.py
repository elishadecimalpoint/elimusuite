from decimal import Decimal

from django.urls import reverse

from analytics.tests import AnalyticsBase, Ctx
from academics.models import ClassTeacher
from school.models import Guardian, FeeItem, FeeCharge, StaffMember, SMSMessage
from .models import ParentNotice, NoticeRecipient, NoticeTag


class ParentMessageTests(AnalyticsBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.g1 = Guardian.objects.create(full_name='Rose Achieng', phone='0711000001')
            cls.g2 = Guardian.objects.create(full_name='Tom Brian', phone='0711000002')
            cls.st['Achieng'].guardians.add(cls.g1)
            cls.st['Brian'].guardians.add(cls.g2)
            cls.st['Chebet'].guardians.add(cls.g1)       # same parent, other stream
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=cls.st['Achieng'], academic_year=cls.year, term=cls.term, fee_item=item, amount=Decimal('12500'))
            cls.ct = StaffMember.objects.create(full_name='Mrs Class Teacher', staff_number='CT1', role='Teacher', phone='0722000000')
            ClassTeacher.objects.create(stream=cls.east, teacher=cls.ct)

    def post(self, **kw):
        data = {'title': 'Academic day', 'scope': 'STREAM', 'stream': self.east.pk, 'by_sms': '1', 'by_portal': '1'}
        data.update(kw)
        return self.client.post(reverse('parent_notice_compose'), data)

    def test_all_three_personalised_and_tags(self):
        self.staff('dp', 'deputy-principal')
        r = self.post(include_info='1', info_text='Meet the teachers.', event_date='2028-02-10T09:00', venue='Hall', tag_staff='1',
                      include_results='1', exam=self.mid.pk, include_fees='1', action='preview')
        self.assertContains(r, 'Preview')
        self.assertContains(r, 'Mrs Class Teacher')
        r = self.post(include_info='1', info_text='Meet the teachers.', event_date='2028-02-10T09:00', venue='Hall', tag_staff='1',
                      include_results='1', exam=self.mid.pk, include_fees='1', action='send')
        with Ctx(self.school.pk):
            n = ParentNotice.objects.get()
            recips = {x.student.first_name: x for x in NoticeRecipient.objects.filter(notice=n)}
            self.assertEqual(set(recips), {'Achieng', 'Brian'})        # East stream only
            body = recips['Achieng'].body
            self.assertIn('Meet the teachers', body)
            self.assertIn('Mid-term', body)
            self.assertIn('12,500', body)
            self.assertIn('Venue: Hall', body)
            self.assertIn('no fee balance', recips['Brian'].body)
            tags = NoticeTag.objects.filter(notice=n)
            reasons = ' '.join(t.reason for t in tags)
            self.assertIn('Class teacher, Grade 12 East', reasons)
            self.assertIn('Deputy Principal', reasons)
            self.assertTrue(SMSMessage.objects.filter(recipient='0722000000').exists())

    def test_info_only_goes_once_per_parent_for_whole_grade(self):
        self.staff('pr', 'principal')
        self.post(scope='CLASS', class_level=self.f3.pk, include_info='1', info_text='Closing on Friday.', action='send')
        with Ctx(self.school.pk):
            self.assertEqual(NoticeRecipient.objects.filter(guardian=self.g1).count(), 1)   # two children, one message

    def test_results_only_for_one_learner_and_parent_sees_it(self):
        self.staff('exo', 'examination-officer')
        self.post(scope='STUDENT', student_q='A1', include_results='1', exam=self.mid.pk, action='send', tag_staff='1')
        with Ctx(self.school.pk):
            self.assertEqual(NoticeRecipient.objects.count(), 1)
            self.assertEqual(NoticeTag.objects.count(), 0)         # tagging is for information messages
            from django.contrib.auth import get_user_model
            u = get_user_model().objects.create_user('rose', password='x')
            self.g1.user = u
            self.g1.save()
        self.client.force_login(u)
        self.assertContains(self.client.get(reverse('notice_inbox')), 'Mid-term')

    def test_teacher_cannot_message_parents_and_validation(self):
        self.staff('t', 'teacher')
        self.assertEqual(self.client.get(reverse('parent_notice_compose')).status_code, 403)
        self.staff('d', 'dos')
        r = self.post(action='send')
        self.assertContains(r, 'Choose what to send')
