from datetime import datetime, time, timedelta
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from academics.tests import Base
from school.models import AttendanceRecord, SMSMessage, Student, SchoolProfile
from school.tenant import set_current_school_id, reset_current_school_id
from gate.models import GateSettings, GateScan, AbsenceAlertRun
from gate import services


class Ctx:
    def __init__(self, sid):
        self.sid = sid

    def __enter__(self):
        self.t = set_current_school_id(self.sid)

    def __exit__(self, *a):
        reset_current_school_id(self.t)


def at(h, m):
    return timezone.make_aware(datetime.combine(timezone.localdate(), time(h, m)))


class GateTests(Base):
    def test_scan_in_marks_register_and_sms_parent_then_out(self):
        self.staff('gk', 'gatekeeper')
        r = self.client.post(reverse('gate_desk'), {'code': self.student.admission_number.lower()}, follow=True)
        self.assertContains(r, 'Arrived: Baraka Mutua')
        with Ctx(self.school.pk):
            GateScan.objects.filter(student=self.student).update(scanned_at=at(7, 0), date=timezone.localdate())
            scan = GateScan.objects.get(student=self.student)
            self.assertEqual(scan.direction, 'IN')
            self.assertIn(AttendanceRecord.objects.get(student=self.student, date=timezone.localdate()).status, ('PRESENT', 'LATE'))
            self.assertIn('arrived at school', SMSMessage.objects.latest('id').message)
            # a repeat scan straight away is ignored, a later one is a departure
            services.record_scan(self.student, school=self.school, when=scan.scanned_at + timedelta(seconds=30), direction='IN')
            self.assertEqual(GateScan.objects.filter(student=self.student).count(), 1)
            s2, _, _ = services.record_scan(self.student, school=self.school, when=scan.scanned_at + timedelta(hours=8))
            self.assertEqual(s2.direction, 'OUT')

    def test_late_arrival_and_absent_mark_upgraded(self):
        with Ctx(self.school.pk):
            AttendanceRecord.objects.create(student=self.other, date=timezone.localdate(), status='ABSENT')
            cfg = GateSettings.for_school(self.school.pk)
            cfg.late_after, cfg.sms_on_arrival = time(7, 30), False
            cfg.save()
            scan, msg, tone = services.record_scan(self.other, school=self.school, when=at(8, 5))
            self.assertTrue(scan.late)
            self.assertIn('LATE', msg)
            self.assertEqual(AttendanceRecord.objects.get(student=self.other, date=timezone.localdate()).status, 'LATE')

    def test_unknown_code_and_permissions(self):
        self.staff('t1', 'teacher')
        self.assertEqual(self.client.get(reverse('gate_desk')).status_code, 403)
        self.assertEqual(self.client.get(reverse('gate_today')).status_code, 200)
        self.staff('gk2', 'gatekeeper')
        r = self.client.post(reverse('gate_desk'), {'code': 'NOPE'}, follow=True)
        self.assertContains(r, 'is not a learner admission number')

    def test_absence_alerts_once_per_day_skip_arrived(self):
        self.staff('dp', 'deputy-principal')
        with Ctx(self.school.pk):
            from school.models import Guardian
            self.other.guardians.add(Guardian.objects.create(full_name='Hassan Otieno', phone='0733222111'))
            services.record_scan(self.student, school=self.school, when=at(7, 0))
        self.client.post(reverse('gate_today'), {'alerts': '1'})
        with Ctx(self.school.pk):
            run = AbsenceAlertRun.objects.get()
            self.assertEqual(run.learners, 1)  # Amina only
            self.assertEqual(run.sms_sent, 1)
            self.assertTrue(SMSMessage.objects.filter(recipient='0733222111', message__contains='has not been recorded at school').exists())
            self.assertIsNone(services.send_absence_alerts(self.school))

    def test_scheduled_alerts_need_enough_scans(self):
        with Ctx(self.school.pk):
            cfg = GateSettings.for_school(self.school.pk)
            cfg.absence_alerts, cfg.min_scans_for_alerts = True, 60
            cfg.save()
        monday = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
        res = services.run_scheduled(today=monday)
        self.assertIn('skipped', res[0])
        with Ctx(self.school.pk):
            GateScan.objects.create(student=self.student, direction='IN', date=monday)
            GateScan.objects.create(student=self.other, direction='IN', date=monday)
        res = services.run_scheduled(today=monday)
        self.assertIn('0 absent', res[0])
        self.assertEqual(services.run_scheduled(today=monday + timedelta(days=5)), [])  # Saturday

    def test_offline_sync_and_cards_pdf(self):
        self.staff('gk3', 'gatekeeper')
        when = (timezone.now() - timedelta(minutes=20)).isoformat()
        r = self.client.post(reverse('gate_sync'), data=[{'code': self.other.admission_number, 'direction': 'IN', 'at': when}, {'code': 'X1'}],
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        res = r.json()['results']
        self.assertTrue(res[0]['ok'])
        self.assertFalse(res[1]['ok'])
        with Ctx(self.school.pk):
            self.assertEqual(GateScan.objects.get(student=self.other).method, 'OFFLINE')
        pdf = self.client.get(reverse('gate_cards'))
        self.assertEqual(pdf['Content-Type'], 'application/pdf')
        self.assertTrue(pdf.content.startswith(b'%PDF'))
        self.assertEqual(self.client.get(reverse('gate_settings')).status_code, 200)

    def test_other_school_learner_not_found(self):
        other = SchoolProfile.objects.create(name='Other', status='ACTIVE')
        with Ctx(other.pk):
            from school.models import ClassLevel
            lvl = ClassLevel.objects.create(name='Grade 7', level_type='JUNIOR')
            Student.objects.create(admission_number='ZZ9', first_name='X', last_name='Y', class_level=lvl)
        self.staff('gk4', 'gatekeeper')
        r = self.client.post(reverse('gate_desk'), {'code': 'ZZ9'}, follow=True)
        self.assertContains(r, 'is not a learner admission number')
