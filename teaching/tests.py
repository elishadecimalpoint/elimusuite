from datetime import time, timedelta

from django.urls import reverse
from django.utils import timezone

from academics.models import Strand, SubStrand, ReportCard
from academics.tests import Base
from school.models import StaffMember, Lesson, AttendanceRecord, Student
from school.tenant import set_current_school_id, reset_current_school_id
from .models import (LessonRegister, LessonAttendanceMark, CoverageRecord, BankComment, Badge, BadgeAward, PackagedLesson, PackagedLessonItem,
                     LessonProgress, TutorChat, TutorMessage, ToolSetting)


class TeachingBase(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)
        self.teacher_staff = StaffMember.objects.create(full_name='Ms Chebet', staff_number='T9', role='Teacher')

    def tearDown(self):
        reset_current_school_id(self.tok)

    def lesson_today(self):
        today = timezone.localdate()
        return Lesson.objects.create(class_level=self.level, stream=self.stream, subject=self.maths, teacher=self.teacher_staff, day=today.weekday(),
                                     start_time=time(8, 0), end_time=time(8, 40))


class LessonAttendanceTests(TeachingBase):
    def test_take_register_and_skipped_lesson_report(self):
        lesson = self.lesson_today()
        today = timezone.localdate()
        AttendanceRecord.objects.create(student=self.student, date=today, status='PRESENT')
        self.staff('tch1', 'teacher')
        self.assertContains(self.client.get(reverse('lesson_attendance_home') + '?all=1'), 'Not taken')
        url = reverse('lesson_register', args=[lesson.pk, today.isoformat()])
        self.client.post(url, {'topic': 'Fractions', f's{self.student.pk}': 'ABSENT', f's{self.other.pk}': 'PRESENT'})
        reg = LessonRegister.objects.get()
        self.assertEqual(reg.topic, 'Fractions')
        self.assertEqual(LessonAttendanceMark.objects.get(student=self.student).status, 'ABSENT')
        # saving again updates, never duplicates
        self.client.post(url, {f's{self.student.pk}': 'LATE'})
        self.assertEqual(LessonAttendanceMark.objects.filter(student=self.student).count(), 1)
        self.client.post(url, {f's{self.student.pk}': 'ABSENT'})
        r = self.client.get(reverse('lesson_attendance_report'))
        self.assertContains(r, 'Baraka Mutua')   # absent in lesson, present at school → skipped

    def test_future_register_rejected(self):
        lesson = self.lesson_today()
        self.staff('tch2', 'teacher')
        r = self.client.get(reverse('lesson_register', args=[lesson.pk, (timezone.localdate() + timedelta(days=2)).isoformat()]))
        self.assertEqual(r.status_code, 404)


class CoverageTests(TeachingBase):
    def test_update_and_overview(self):
        st = Strand.objects.create(subject=self.maths, class_level=self.level, name='Numbers')
        ss = SubStrand.objects.create(strand=st, name='Whole numbers', suggested_lessons=6)
        SubStrand.objects.create(strand=st, name='Fractions', suggested_lessons=8)
        self.staff('tch3', 'teacher')
        q = f'?term={self.term.pk}&class={self.level.pk}&subject={self.maths.pk}'
        r = self.client.post(reverse('coverage_home') + q, {'sub_strand': ss.pk, 'class_level': self.level.pk, 'status': 'COVERED', 'lessons': 7})
        rec = CoverageRecord.objects.get()
        self.assertEqual((rec.status, rec.lessons_taught), ('COVERED', 7))
        self.assertEqual(rec.date_covered, timezone.localdate())
        page = self.client.get(reverse('coverage_home') + q)
        self.assertContains(page, '1 / 2')
        self.assertContains(page, '50%')
        self.assertContains(self.client.get(reverse('coverage_overview') + f'?term={self.term.pk}'), '1 / 2')
        self.client.post(reverse('coverage_home') + q, {'sub_strand': ss.pk, 'class_level': self.level.pk, 'status': ''})
        self.assertEqual(CoverageRecord.objects.count(), 0)


class CommentBankTests(TeachingBase):
    def test_starters_placeholders_and_suggest_endpoint(self):
        self.staff('tch4', 'teacher')
        self.client.post(reverse('comment_bank'), {'action': 'starters'})
        self.assertGreater(BankComment.objects.count(), 10)
        c = BankComment.objects.create(kind='CLASS_TEACHER', band='EE', text='{name} is brilliant and {he} loves {his} books.')
        self.assertEqual(c.fill(self.student), 'Baraka is brilliant and they loves their books.')  # no gender recorded → neutral
        self.student.gender = 'M'
        self.assertEqual(c.fill(self.student), 'Baraka is brilliant and he loves his books.')
        card = ReportCard.objects.create(student=self.student, term=self.term, class_level=self.level, stream=self.stream)
        j = self.client.get(reverse('comment_bank_suggest'), {'card': card.pk, 'kind': 'CLASS_TEACHER'}).json()
        self.assertTrue(any('Baraka' in x['text'] for x in j['comments']))
        self.assertNotIn('{name}', ''.join(x['text'] for x in j['comments']))

    def test_picker_present_on_report_card_page(self):
        self.staff('tch5', 'teacher')
        card = ReportCard.objects.create(student=self.student, term=self.term, class_level=self.level, stream=self.stream)
        self.assertContains(self.client.get(reverse('report_card_edit', args=[card.pk])), 'es-cb-list')


class BadgeTests(TeachingBase):
    def test_award_and_portal_visibility(self):
        self.staff('tch6', 'teacher')
        self.client.post(reverse('badges_home'), {'action': 'defaults'})
        b = Badge.objects.get(name='Helpful friend')
        r = self.client.post(reverse('badge_award'), {'class': self.level.pk, 'badge': b.pk, 'students': [self.student.pk], 'reason': 'Helped a new learner'})
        self.assertEqual(BadgeAward.objects.count(), 1)
        self.client.force_login(self.parent_user)
        self.assertContains(self.client.get(reverse('portal_badges')), 'Helpful friend')
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse('portal_badges')), 'Helped a new learner')

    def test_parent_cannot_award(self):
        self.client.force_login(self.parent_user)
        self.assertEqual(self.client.get(reverse('badge_award')).status_code, 403)


class PackagedLessonTests(TeachingBase):
    def test_build_publish_and_learner_completes(self):
        self.staff('tch7', 'teacher')
        r = self.client.post(reverse('packaged_lessons'), {'title': 'Adding fractions', 'subject': self.maths.pk, 'class_level': self.level.pk, 'summary': 'Intro', 'objectives': 'Add unlike fractions'})
        lesson = PackagedLesson.objects.get()
        self.client.post(reverse('packaged_lesson', args=[lesson.pk]), {'action': 'publish'})
        lesson.refresh_from_db()
        self.assertEqual(lesson.status, 'DRAFT')   # nothing to publish yet
        self.client.post(reverse('packaged_lesson', args=[lesson.pk]), {'kind': 'NOTES', 'title': 'Read this', 'body': 'Find a common denominator.'})
        bad = self.client.post(reverse('packaged_lesson', args=[lesson.pk]), {'kind': 'VIDEO', 'title': 'Clip', 'url': 'http://insecure.example/x'})
        self.assertContains(bad, 'secure (https)')
        self.client.post(reverse('packaged_lesson', args=[lesson.pk]), {'action': 'publish'})
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse('portal_lessons')), 'Adding fractions')
        self.assertContains(self.client.get(reverse('portal_lesson', args=[lesson.pk, self.student.pk])), 'common denominator')
        self.client.post(reverse('portal_lesson', args=[lesson.pk, self.student.pk]))
        self.assertTrue(LessonProgress.objects.filter(student=self.student).exists())

    def test_unpublished_lesson_hidden_and_other_class_blocked(self):
        l = PackagedLesson.objects.create(title='Draft one', subject=self.maths, class_level=self.level)
        self.client.force_login(self.student_user)
        self.assertNotContains(self.client.get(reverse('portal_lessons')), 'Draft one')
        self.assertEqual(self.client.get(reverse('portal_lesson', args=[l.pk, self.student.pk])).status_code, 404)


class ToolsAndTutorTests(TeachingBase):
    def test_tools_open_and_can_be_disabled(self):
        self.client.force_login(self.student_user)
        self.assertContains(self.client.get(reverse('learning_tool', args=['times-tables'])), 'tt-start')
        self.staff('dp9', 'deputy-principal')
        self.client.post(reverse('learning_tools'), {})   # unticked everything
        self.assertFalse(ToolSetting.objects.get(key='times-tables').enabled)
        self.client.force_login(self.student_user)
        self.assertEqual(self.client.get(reverse('learning_tool', args=['times-tables'])).status_code, 404)

    def test_tutor_offline_reply_uses_curriculum_and_logs_chat(self):
        st = Strand.objects.create(subject=self.maths, class_level=self.level, name='Numbers')
        SubStrand.objects.create(strand=st, name='Fractions and decimals', suggested_lessons=6)
        self.client.force_login(self.student_user)
        r = self.client.post(reverse('portal_tutor'), {'message': 'Please explain fractions to me'})
        chat = TutorChat.objects.get()
        self.assertEqual(chat.messages.count(), 2)
        reply = chat.messages.filter(from_learner=False).get().text
        self.assertIn('Fractions and decimals', reply)
        self.assertFalse(chat.flagged)

    def test_distress_message_flags_chat_and_gives_support(self):
        self.client.force_login(self.student_user)
        self.client.post(reverse('portal_tutor'), {'message': 'I want to die and nobody listens'})
        chat = TutorChat.objects.get()
        self.assertTrue(chat.flagged)
        self.assertIn('116', chat.messages.filter(from_learner=False).get().text)
        self.staff('tch8', 'teacher')
        self.assertContains(self.client.get(reverse('tutor_chats')), 'Needs a check-in')
        self.client.post(reverse('tutor_chat_staff', args=[chat.pk]))
        chat.refresh_from_db()
        self.assertTrue(chat.reviewed)

    def test_parent_reads_but_cannot_send_and_other_learner_cannot_open_chat(self):
        self.client.force_login(self.student_user)
        self.client.post(reverse('portal_tutor'), {'message': 'help with algebra'})
        chat = TutorChat.objects.get()
        self.client.force_login(self.parent_user)
        self.assertContains(self.client.get(reverse('tutor_chat_view', args=[chat.pk])), 'help with algebra')
        self.client.post(reverse('portal_tutor'), {'message': 'from parent'})
        self.assertEqual(TutorMessage.objects.filter(text='from parent').count(), 0)
