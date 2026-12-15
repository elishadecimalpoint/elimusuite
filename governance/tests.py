import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school.models import StaffMember, AuditEvent
from school.tenant import set_current_school_id, reset_current_school_id
from .models import AppraisalCycle, Appraisal, AppraisalScore, DataRequest
from .views import score_band, weighted

PW = 'Pass12345!x'


class GovBase(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def staff_with_record(self, username, role, name):
        u = self.staff(username, role)
        sm = StaffMember.objects.create(full_name=name, staff_number=username.upper(), role='Teacher', user=u)
        return u, sm


class AppraisalTests(GovBase):
    def test_band_boundaries_and_weighting(self):
        self.assertEqual([score_band(Decimal(x)) for x in ('4.5', '3.5', '2.5', '1.5', '1.0')], ['Outstanding', 'Very good', 'Satisfactory', 'Needs improvement', 'Unsatisfactory'])

    def test_full_workflow(self):
        teacher_u, teacher = self.staff_with_record('mrkoech', 'teacher', 'Mr Koech')
        princ_u, princ = self.staff_with_record('princ9', 'principal', 'Mrs Principal')
        self.client.force_login(princ_u)
        self.client.post(reverse('appraisals_home'), {'name': 'Term 1 2028', 'start_date': '2028-01-05', 'end_date': '2028-04-04'})
        cycle = AppraisalCycle.objects.get()
        self.assertEqual(cycle.criteria.count(), 6)
        self.client.post(reverse('appraisal_cycle', args=[cycle.pk]), {'action': 'start'})
        self.assertEqual(cycle.appraisals.count(), 2)
        ap = Appraisal.objects.get(staff=teacher)
        crits = list(cycle.criteria.all())
        # staff self-assess
        self.client.force_login(teacher_u)
        self.client.post(reverse('appraisal_detail', args=[ap.pk]), dict({'action': 'self', 'self_comments': 'Good term'}, **{f'r{c.pk}': '4' for c in crits}))
        ap.refresh_from_db()
        self.assertEqual(ap.status, 'REVIEW')
        # staff cannot rate themselves as appraiser
        self.client.post(reverse('appraisal_detail', args=[ap.pk]), dict({'action': 'review'}, **{f'm{c.pk}': '5' for c in crits}))
        ap.refresh_from_db()
        self.assertEqual(ap.status, 'REVIEW')
        # appraiser must rate every criterion
        self.client.force_login(princ_u)
        self.client.post(reverse('appraisal_detail', args=[ap.pk]), {'action': 'review', f'm{crits[0].pk}': '5'})
        ap.refresh_from_db()
        self.assertEqual(ap.status, 'REVIEW')
        data = {'action': 'review', 'targets': 'Improve marking turnaround', 'strengths': 'Punctual'}
        data.update({f'm{c.pk}': '5' if c.weight == 3 else '3' for c in crits})
        self.client.post(reverse('appraisal_detail', args=[ap.pk]), data)
        ap.refresh_from_db()
        # weights: 3 + 2+2+2+1+2 = 12; score = (5*3 + 3*9) / 12 = 3.50
        self.assertEqual((ap.status, ap.overall_score, ap.band), ('REVIEWED', Decimal('3.50'), 'Very good'))
        self.client.force_login(teacher_u)
        self.client.post(reverse('appraisal_detail', args=[ap.pk]), {'action': 'acknowledge', 'staff_comments': 'Agreed'})
        ap.refresh_from_db()
        self.assertEqual((ap.status, ap.staff_comments), ('DONE', 'Agreed'))

    def test_privacy_between_staff(self):
        a_u, a = self.staff_with_record('mra', 'teacher', 'Mr A')
        b_u, b = self.staff_with_record('mrb', 'teacher', 'Mr B')
        cycle = AppraisalCycle.objects.create(name='C', start_date='2028-01-01', end_date='2028-04-01')
        ap_b = Appraisal.objects.create(cycle=cycle, staff=b)
        self.client.force_login(a_u)
        self.assertEqual(self.client.get(reverse('appraisal_detail', args=[ap_b.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('appraisal_cycle', args=[cycle.pk])).status_code, 403)
        self.client.force_login(b_u)
        self.assertEqual(self.client.get(reverse('appraisal_detail', args=[ap_b.pk])).status_code, 200)


class DataRequestTests(GovBase):
    def test_log_verify_export_and_audit(self):
        self.staff('princ10', 'principal')
        today = timezone.localdate()
        r = self.client.post(reverse('data_requests'), {'kind': 'ACCESS', 'requester_name': 'Mary Mutua', 'relationship': 'Parent', 'student': self.student.pk, 'received_on': today.isoformat(),
                                                        'due_on': (today + timezone.timedelta(days=14)).isoformat()})
        req = DataRequest.objects.get()
        url = reverse('data_request_detail', args=[req.pk])
        # no export before identity is verified
        r = self.client.get(url + '?export=json')
        self.assertEqual(r.status_code, 302)
        self.client.post(url, {'identity_verified': '1', 'status': 'PROGRESS'})
        r = self.client.get(url + '?export=json')
        data = json.loads(r.content)
        self.assertEqual(data['learner']['name'], 'Baraka Mutua')
        self.assertTrue(AuditEvent.objects.filter(action='DATA_EXPORT').exists())
        # declining needs a reason
        self.client.post(url, {'identity_verified': '1', 'status': 'REFUSED', 'outcome': ''})
        req.refresh_from_db()
        self.assertEqual(req.status, 'PROGRESS')
        self.client.post(url, {'identity_verified': '1', 'status': 'REFUSED', 'outcome': 'Requester is not the guardian'})
        req.refresh_from_db()
        self.assertEqual((req.status, req.completed_on), ('REFUSED', today))

    def test_only_authorised_roles(self):
        self.staff('tch11', 'teacher')
        self.assertEqual(self.client.get(reverse('data_requests')).status_code, 403)
        self.assertEqual(self.client.get(reverse('activity_log')).status_code, 403)


class ActivityLogTests(GovBase):
    def test_filter_and_export(self):
        self.staff('princ11', 'principal')
        AuditEvent.objects.create(action='RECORD_EXPENSE', model_name='Expense', object_reference='7', details='fuel for KDA 123A')
        AuditEvent.objects.create(action='SOMETHING_ELSE', details='unrelated')
        page = self.client.get(reverse('activity_log') + '?q=fuel')
        self.assertContains(page, 'RECORD_EXPENSE')
        self.assertNotContains(page, 'SOMETHING_ELSE')
        csv = self.client.get(reverse('activity_log') + '?export=csv&q=fuel').content.decode()
        self.assertIn('fuel for KDA 123A', csv)
        self.assertNotIn('unrelated', csv)
