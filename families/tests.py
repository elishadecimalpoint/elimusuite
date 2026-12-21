from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school.models import StaffMember, SMSMessage
from school.tenant import set_current_school_id, reset_current_school_id
from .models import MeetingSession, MeetingSlot, Survey, SurveyQuestion, SurveyResponse, SurveyAnswer, ConsentForm, ConsentResponse


class FamiliesBase(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)
        self.teacher = StaffMember.objects.create(full_name='Mr Kiprop', staff_number='T1', role='Teacher')

    def tearDown(self):
        reset_current_school_id(self.tok)


class MeetingTests(FamiliesBase):
    def test_generate_book_and_cancel(self):
        self.staff('dp1', 'deputy-principal')
        tomorrow = timezone.localdate() + timedelta(days=1)
        r = self.client.post(reverse('meetings_home'), {'title': 'Term 1 parents day', 'date': tomorrow.isoformat(), 'start_time': '09:00', 'end_time': '10:00', 'slot_minutes': 15, 'venue': 'Hall'})
        sess = MeetingSession.objects.get()
        self.assertRedirects(r, reverse('meeting_detail', args=[sess.pk]))
        self.client.post(reverse('meeting_detail', args=[sess.pk]), {'action': 'generate', 'teachers': [self.teacher.pk]})
        self.assertEqual(sess.slots.count(), 4)
        slot = sess.slots.first()
        self.client.force_login(self.parent_user)
        r = self.client.post(reverse('portal_meetings'), {'action': 'book', 'slot': slot.pk, 'student': self.student.pk, 'note': 'Maths progress'})
        slot.refresh_from_db()
        self.assertEqual((slot.status, slot.student_id), ('BOOKED', self.student.pk))
        # the same slot cannot be taken twice, and a parent cannot hold two overlapping slots
        other = sess.slots.exclude(pk=slot.pk).first()
        self.client.post(reverse('portal_meetings'), {'action': 'book', 'slot': slot.pk, 'student': self.student.pk})
        self.assertEqual(MeetingSlot.objects.filter(status='BOOKED').count(), 1)
        self.client.post(reverse('portal_meetings'), {'action': 'book', 'slot': other.pk, 'student': self.student.pk})
        self.assertEqual(MeetingSlot.objects.filter(status='BOOKED').count(), 2)
        self.client.post(reverse('portal_meetings'), {'action': 'cancel', 'slot': slot.pk})
        slot.refresh_from_db()
        self.assertEqual(slot.status, 'FREE')
        self.assertIsNone(slot.guardian)

    def test_a_parent_cannot_book_for_someone_elses_child(self):
        self.staff('dp2', 'deputy-principal')
        sess = MeetingSession.objects.create(title='Day', date=timezone.localdate() + timedelta(days=1), start_time='09:00', end_time='09:30', slot_minutes=15)
        self.client.post(reverse('meeting_detail', args=[sess.pk]), {'action': 'generate', 'teachers': [self.teacher.pk]})
        slot = sess.slots.first()
        self.client.force_login(self.parent_user)
        self.client.post(reverse('portal_meetings'), {'action': 'book', 'slot': slot.pk, 'student': self.other.pk})
        slot.refresh_from_db()
        self.assertEqual(slot.status, 'FREE')

    def test_teacher_cannot_manage(self):
        self.staff('tch', 'teacher')
        r = self.client.post(reverse('meetings_home'), {'title': 'x', 'date': '2030-01-01', 'start_time': '09:00', 'end_time': '10:00', 'slot_minutes': 10})
        self.assertEqual(MeetingSession.objects.count(), 0)
        self.assertEqual(self.client.get(reverse('meetings_home')).status_code, 200)


class SurveyTests(FamiliesBase):
    def make(self, anonymous=False):
        s = Survey.objects.create(title='Lunch feedback', audience='PARENTS', anonymous=anonymous, status='OPEN')
        q1 = SurveyQuestion.objects.create(survey=s, text='Rate the lunch', kind='RATING', order=1)
        q2 = SurveyQuestion.objects.create(survey=s, text='Favourite', kind='CHOICE', choices='Ugali\nRice', order=2)
        return s, q1, q2

    def test_cannot_open_without_questions(self):
        self.staff('p1', 'principal')
        s = Survey.objects.create(title='Empty', audience='PARENTS')
        self.client.post(reverse('survey_detail', args=[s.pk]), {'action': 'open'})
        s.refresh_from_db()
        self.assertEqual(s.status, 'DRAFT')

    def test_parent_answers_once_and_results_summarise(self):
        s, q1, q2 = self.make()
        self.client.force_login(self.parent_user)
        r = self.client.post(reverse('survey_answer', args=[s.pk]), {f'q{q1.pk}': '4', f'q{q2.pk}': 'Rice'})
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.client.post(reverse('survey_answer', args=[s.pk]), {f'q{q1.pk}': '1', f'q{q2.pk}': 'Ugali'})
        self.assertEqual(SurveyResponse.objects.count(), 1)
        self.staff('p2', 'principal')
        page = self.client.get(reverse('survey_detail', args=[s.pk]))
        self.assertContains(page, 'Average 4.00')
        self.assertContains(page, 'Rice: 1')

    def test_required_question_and_invalid_choice_rejected(self):
        s, q1, q2 = self.make()
        self.client.force_login(self.parent_user)
        r = self.client.post(reverse('survey_answer', args=[s.pk]), {f'q{q1.pk}': '9', f'q{q2.pk}': 'Pizza'})
        self.assertContains(r, 'Please answer this question')
        self.assertEqual(SurveyResponse.objects.count(), 0)

    def test_anonymous_survey_stores_no_user_and_wrong_audience_blocked(self):
        s, q1, q2 = self.make(anonymous=True)
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(reverse('survey_answer', args=[s.pk])).status_code, 403)
        self.client.force_login(self.parent_user)
        self.client.post(reverse('survey_answer', args=[s.pk]), {f'q{q1.pk}': '5', f'q{q2.pk}': 'Rice'})
        self.assertIsNone(SurveyResponse.objects.get().user)


class ConsentTests(FamiliesBase):
    def test_parent_signs_and_staff_sees_counts_and_reminders(self):
        c = ConsentForm.objects.create(title='Museum trip', body='A day trip.', class_level=self.level, status='OPEN', deadline=timezone.localdate() + timedelta(days=5))
        self.client.force_login(self.parent_user)
        self.assertContains(self.client.get(reverse('portal_consents')), 'Museum trip')
        self.client.post(reverse('portal_consent_sign', args=[c.pk, self.student.pk]), {'decision': 'YES', 'signed_name': 'Mary Mutua', 'note': 'Has allergies'})
        r = ConsentResponse.objects.get()
        self.assertEqual((r.decision, r.signed_name, r.guardian.full_name), ('YES', 'Mary Mutua', 'Mary Mutua'))
        # changing the answer updates rather than duplicates
        self.client.post(reverse('portal_consent_sign', args=[c.pk, self.student.pk]), {'decision': 'NO', 'signed_name': 'Mary Mutua'})
        self.assertEqual(ConsentResponse.objects.get().decision, 'NO')
        # the other child's parent cannot sign for this learner
        self.assertEqual(self.client.get(reverse('portal_consent_sign', args=[c.pk, self.other.pk])).status_code, 404)
        self.staff('dp3', 'deputy-principal')
        page = self.client.get(reverse('consent_detail', args=[c.pk]))
        self.assertContains(page, 'Waiting')
        self.client.post(reverse('consent_detail', args=[c.pk]), {'action': 'remind'})
        self.assertFalse(SMSMessage.objects.exists())  # Amina has no guardian phone on file, Baraka already answered
        csv = self.client.get(reverse('consent_detail', args=[c.pk]) + '?export=csv').content.decode()
        self.assertIn('Baraka Mutua', csv)
        self.assertIn('Consent declined', csv)

    def test_form_for_other_class_not_offered(self):
        from school.models import ClassLevel
        other_level = ClassLevel.objects.create(name='Grade 8', level_type='JUNIOR')
        c = ConsentForm.objects.create(title='G8 trip', body='x', class_level=other_level, status='OPEN')
        self.client.force_login(self.parent_user)
        self.assertNotContains(self.client.get(reverse('portal_consents')), 'G8 trip')
        self.assertEqual(self.client.get(reverse('portal_consent_sign', args=[c.pk, self.student.pk])).status_code, 403)
