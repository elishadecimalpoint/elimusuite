import json
import os
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from academics.tests import Base, PW
from school.models import AttendanceRecord, FeeCharge, FeeItem, Mark, Payment, SchoolMembership, SchoolRole, SchoolProfile, SMSMessage, StaffMember, Student, ClassLevel
from school.tenant import set_current_school_id, reset_current_school_id
from mobileapi.models import ApiToken


class Ctx:
    def __init__(self, pk): self.pk = pk
    def __enter__(self): self.t = set_current_school_id(self.pk)
    def __exit__(self, *a): reset_current_school_id(self.t)


class ApiBase(Base):
    def make(self, username, role):
        u = get_user_model().objects.create_user(username, password=PW, is_staff=True)
        m = SchoolMembership.objects.create(school=self.school, user=u)
        m.roles.add(SchoolRole.objects.get(school=self.school, code=role))
        return u

    def login(self, username):
        r = self.client.post(reverse('api_login'), data={'username': username, 'password': PW, 'device': 'Pixel test'}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['token']

    def call(self, token, name, *args, method='get', data=None, **params):
        url = reverse(name, args=args)
        h = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
        if method == 'post':
            return self.client.post(url, data=json.dumps(data or {}), content_type='application/json', **h)
        return self.client.get(url, params, **h)


class AuthTests(ApiBase):
    def test_login_me_logout_and_bad_tokens(self):
        self.make('tch', 'teacher')
        bad = self.client.post(reverse('api_login'), data={'username': 'tch', 'password': 'nope'}, content_type='application/json')
        self.assertEqual(bad.status_code, 401)
        tok = self.login('tch')
        self.assertEqual(ApiToken.objects.get().device, 'Pixel test')
        me = self.call(tok, 'api_me').json()
        self.assertEqual(me['kind'], 'staff')
        self.assertTrue(me['features']['attendance'])
        self.assertFalse(me['features']['finance'])
        self.assertEqual(me['school']['name'], 'Hillside Academy')
        self.assertEqual(self.client.get(reverse('api_me'), HTTP_AUTHORIZATION='Bearer es_wrong').status_code, 401)
        self.assertEqual(self.client.get(reverse('api_me')).status_code, 401)
        self.call(tok, 'api_logout', method='post')
        self.assertEqual(self.call(tok, 'api_me').status_code, 401)

    def test_login_throttle(self):
        for _ in range(8):
            self.client.post(reverse('api_login'), data={'username': 'ghost', 'password': 'x'}, content_type='application/json')
        r = self.client.post(reverse('api_login'), data={'username': 'ghost', 'password': 'x'}, content_type='application/json')
        self.assertEqual(r.status_code, 429)

    @mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'})
    def test_two_step_login(self):
        u = self.make('princ', 'principal')
        with Ctx(self.school.pk):
            StaffMember.objects.create(full_name='P', staff_number='P1', role='Principal', phone='0711222333', user=u)
        sent = []
        with mock.patch('school.portal_services.send_sms', side_effect=lambda **kw: sent.append(kw['message'])):
            r = self.client.post(reverse('api_login'), data={'username': 'princ', 'password': PW}, content_type='application/json').json()
        self.assertTrue(r['two_factor'])
        self.assertNotIn('token', r)
        import re
        code = re.search(r'(\d{6})', sent[-1]).group(1)
        wrong = self.client.post(reverse('api_verify'), data={'challenge': r['challenge'], 'code': '000000' if code != '000000' else '111111'}, content_type='application/json')
        self.assertEqual(wrong.status_code, 400)
        ok = self.client.post(reverse('api_verify'), data={'challenge': r['challenge'], 'code': code}, content_type='application/json')
        self.assertIn('token', ok.json())

    @mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'})
    def test_teacher_rechecked_after_a_month(self):
        import re
        from datetime import timedelta
        from django.core.cache import cache
        u = self.make('tchm', 'teacher')
        with Ctx(self.school.pk):
            StaffMember.objects.create(full_name='T', staff_number='T9', role='Teacher', phone='0711222444', user=u)
        sent = []
        with mock.patch('school.portal_services.send_sms', side_effect=lambda **kw: sent.append(kw['message'])):
            r = self.client.post(reverse('api_login'), data={'username': 'tchm', 'password': PW}, content_type='application/json').json()
            code = re.search(r'(\d{6})', sent[-1]).group(1)
            tok = self.client.post(reverse('api_verify'), data={'challenge': r['challenge'], 'code': code}, content_type='application/json').json()['token']
            me = self.call(tok, 'api_me').json()
            self.assertTrue(me['security']['sms_codes'])
            ApiToken.objects.update(verified_at=timezone.now() - timedelta(days=31))
            cache.clear()
            due = self.call(tok, 'api_me')
            self.assertEqual(due.status_code, 401)
            self.assertEqual(due.json()['code'], 'reverify')
            self.assertTrue(ApiToken.objects.get().revoked is False)       # still signed in, only needs a code
            self.assertEqual(self.call(tok, 'api_reverify', method='post').json()['sent'], True)
            code = re.search(r'(\d{6})', sent[-1]).group(1)
            self.assertEqual(self.call(tok, 'api_reverify_confirm', method='post', data={'code': '000000' if code != '000000' else '111111'}).status_code, 400)
            self.assertTrue(self.call(tok, 'api_reverify_confirm', method='post', data={'code': code}).json()['ok'])
            self.assertEqual(self.call(tok, 'api_me').status_code, 200)

    @mock.patch.dict(os.environ, {'AT_USERNAME': 'sandbox', 'AT_API_KEY': 'k'})
    def test_payment_needs_sms_code_when_school_requires_it(self):
        import re
        with Ctx(self.school.pk):
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
        from safeguard.models import TwoFactorPolicy
        pol = TwoFactorPolicy.for_school(self.school)
        pol.stepup_roles = ['principal', 'bursar']
        pol.save()
        u = self.make('princp', 'bursar')
        with Ctx(self.school.pk):
            StaffMember.objects.create(full_name='P', staff_number='P7', role='Bursar', phone='0711222555', user=u)
        sent = []
        with mock.patch('school.portal_services.send_sms', side_effect=lambda **kw: sent.append(kw['message'])):
            r = self.client.post(reverse('api_login'), data={'username': 'princp', 'password': PW}, content_type='application/json').json()
            tok = self.client.post(reverse('api_verify'), data={'challenge': r['challenge'], 'code': re.search(r'(\d{6})', sent[-1]).group(1)},
                                   content_type='application/json').json()['token']
            data = {'client_id': 'pp1', 'student': self.student.pk, 'amount': '1000', 'method': 'CASH'}
            first = self.call(tok, 'api_payment_create', method='post', data=data)
            self.assertEqual(first.status_code, 428)
            self.assertEqual(first.json()['code'], 'step_up')
            self.assertIn('confirm this payment', sent[-1])
            wrong = self.call(tok, 'api_payment_create', method='post', data=data | {'otp': '000000' if '000000' not in sent[-1] else '111111'})
            self.assertEqual(wrong.json()['code'], 'step_up_failed')
            ok = self.call(tok, 'api_payment_create', method='post', data=data | {'otp': re.search(r'(\d{6})', sent[-1]).group(1)})
            self.assertEqual(ok.status_code, 200, ok.content)
            self.assertEqual(ok.json()['balance_after'], 9000.0)

    def test_web_session_bridge(self):
        self.make('tch2', 'teacher')
        tok = self.login('tch2')
        r = self.client.get(reverse('api_web_session') + '?next=/attendance/', HTTP_AUTHORIZATION=f'Bearer {tok}')
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, '/attendance/')
        self.assertIn('_auth_user_id', self.client.session)
        r = self.client.get(reverse('api_web_session') + '?next=https://evil.example/', HTTP_AUTHORIZATION=f'Bearer {tok}')
        self.assertEqual(r.url, '/')


class TeacherApiTests(ApiBase):
    def test_attendance_roundtrip_and_replay(self):
        self.make('tch', 'teacher')
        tok = self.login('tch')
        classes = self.call(tok, 'api_classes').json()['classes']
        self.assertEqual(classes[0]['learners'], 2)
        day = timezone.localdate().isoformat()
        sheet = self.call(tok, 'api_attendance', stream=self.stream.pk, date=day).json()
        self.assertEqual(len(sheet['learners']), 2)
        payload = {'client_id': 'abc-1', 'date': day, 'records': [{'student': self.student.pk, 'status': 'ABSENT', 'reason': 'Sick'},
                                                                         {'student': self.other.pk, 'status': 'PRESENT'}, {'student': 999999, 'status': 'PRESENT'}]}
        r = self.call(tok, 'api_attendance_save', method='post', data=payload).json()
        self.assertEqual(r['saved'], 2)
        payload['records'][0]['status'] = 'PRESENT'
        again = self.call(tok, 'api_attendance_save', method='post', data=payload).json()  # replay: not applied twice
        self.assertEqual(again, r)
        with Ctx(self.school.pk):
            self.assertEqual(AttendanceRecord.objects.get(student=self.student, date=timezone.localdate()).status, 'ABSENT')

    def test_marks_sheet_and_save(self):
        self.make('tch', 'teacher')
        tok = self.login('tch')
        exams = self.call(tok, 'api_exams').json()['exams']
        self.assertTrue(any(e['id'] == self.exam.pk for e in exams))
        sheet = self.call(tok, 'api_marks', self.exam.pk, subject=self.maths.pk).json()
        self.assertEqual(sheet['written_max'], 50)
        row = next(x for x in sheet['learners'] if x['id'] == self.student.pk)
        self.assertEqual(row['written'], 40.0)
        r = self.call(tok, 'api_marks_save', self.exam.pk, method='post',
                      data={'subject': self.maths.pk, 'entries': [{'student': self.other.pk, 'written': '45'}, {'student': self.student.pk, 'written': '70'}]}).json()
        self.assertEqual(r['saved'], 1)
        self.assertEqual(len(r['errors']), 1)  # 70 is above the 50 maximum
        with Ctx(self.school.pk):
            self.assertEqual(Mark.objects.get(examination=self.exam, student=self.other, subject=self.maths).score, Decimal('45'))

    def test_bursar_cannot_mark_attendance(self):
        self.make('bur', 'bursar')
        tok = self.login('bur')
        self.assertEqual(self.call(tok, 'api_classes').status_code, 403)


class FamilyApiTests(ApiBase):
    def test_parent_children_detail_statement_and_isolation(self):
        with Ctx(self.school.pk):
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
            Payment.objects.create(student=self.student, term=self.term, receipt_number='R1', amount=Decimal('4000'), method='CASH')
        tok = self.login('parent')
        me = self.call(tok, 'api_me').json()
        self.assertEqual(me['kind'], 'parent')
        kids = self.call(tok, 'api_children').json()['children']
        self.assertEqual([k['id'] for k in kids], [self.student.pk])
        self.assertEqual(kids[0]['balance'], 6000.0)
        d = self.call(tok, 'api_child', self.student.pk).json()
        self.assertEqual(d['fees']['paid'], 4000.0)
        self.assertEqual(d['attendance']['absent'], 1)
        st = self.call(tok, 'api_child_statement', self.student.pk).json()
        self.assertEqual(st['balance'], 6000.0)
        self.assertEqual(self.call(tok, 'api_child', self.other.pk).status_code, 404)  # not their child
        self.assertEqual(self.call(tok, 'api_students').status_code, 403)
        r = self.call(tok, 'api_child_pay', self.student.pk, method='post', data={'phone': '0712345678', 'amount': '100'})
        self.assertEqual(r.status_code, 400)  # M-Pesa not configured
        self.assertIn('not set up', r.json()['error'])


class DeskApiTests(ApiBase):
    def test_gate_scan_batch_replay(self):
        self.make('gk', 'gatekeeper')
        tok = self.login('gk')
        items = [{'code': self.student.admission_number, 'direction': 'IN', 'client_id': 'g1'}, {'code': 'NOPE', 'client_id': 'g2'}]
        r = self.call(tok, 'api_gate_scan', method='post', data=items).json()['results']
        self.assertTrue(r[0]['ok'])
        self.assertFalse(r[1]['ok'])
        again = self.call(tok, 'api_gate_scan', method='post', data=items[:1]).json()['results']
        self.assertEqual(again[0], r[0])
        today = self.call(tok, 'api_gate_today').json()
        self.assertEqual(today['arrived'], 1)

    def test_library_scan_issue_and_return(self):
        from school.models import Book, BookCopy
        with Ctx(self.school.pk):
            book = Book.objects.create(title='Blossoms of the Savannah')
            copy = BookCopy.objects.create(book=book, accession_number='ACC001')
        u = self.make('lib', 'school-admin')
        tok = self.login('lib')
        r = self.call(tok, 'api_library_scan', method='post', data={'code': self.student.admission_number}).json()
        self.assertEqual(r['borrower']['name'], 'Baraka Mutua')
        r = self.call(tok, 'api_library_scan', method='post', data={'code': 'ACC001', 'borrower_kind': 'student', 'borrower_id': self.student.pk}).json()
        self.assertIn('Issued', r['message'])
        self.assertEqual(len(r['borrower']['loans']), 1)
        r = self.call(tok, 'api_library_scan', method='post', data={'code': 'ACC001'}).json()
        self.assertIn('Returned', r['message'])


class AdminApiTests(ApiBase):
    def test_dashboard_search_and_payment(self):
        with Ctx(self.school.pk):
            item = FeeItem.objects.create(name='Tuition')
            FeeCharge.objects.create(student=self.student, academic_year=self.year, term=self.term, fee_item=item, amount=Decimal('10000'))
        self.make('bur', 'bursar')
        tok = self.login('bur')
        dash = self.call(tok, 'api_dashboard').json()
        self.assertEqual(dash['learners'], 2)
        self.assertEqual(dash['fees']['outstanding'], 10000.0)
        found = self.call(tok, 'api_students', q='baraka').json()
        self.assertEqual(found['learners'][0]['balance'], 10000.0)
        self.assertEqual(self.call(tok, 'api_student', self.student.pk).json()['guardians'][0]['phone'], '0700000000')
        bad = self.call(tok, 'api_payment_create', method='post', data={'student': self.student.pk, 'amount': '2500', 'method': 'MPESA'})
        self.assertEqual(bad.status_code, 400)  # M-Pesa code required
        data = {'client_id': 'p1', 'student': self.student.pk, 'amount': '2500', 'method': 'MPESA', 'reference': 'SKL123ABC'}
        r = self.call(tok, 'api_payment_create', method='post', data=data).json()
        self.assertEqual(r['balance_after'], 7500.0)
        self.assertTrue(r['receipt'])
        again = self.call(tok, 'api_payment_create', method='post', data=data).json()  # retried offline submit
        self.assertEqual(again['receipt'], r['receipt'])
        with Ctx(self.school.pk):
            self.assertEqual(Payment.objects.count(), 1)
        dup = self.call(tok, 'api_payment_create', method='post', data=data | {'client_id': 'p2'})
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(self.call(tok, 'api_balances').json()['outstanding'], 7500.0)

    def test_teacher_cannot_record_payment_and_other_school_hidden(self):
        other = SchoolProfile.objects.create(name='Rival', status='ACTIVE')
        with Ctx(other.pk):
            lvl = ClassLevel.objects.create(name='Grade 9', level_type='JUNIOR')
            rival = Student.objects.create(admission_number='R1', first_name='Secret', last_name='Kid', class_level=lvl)
        self.make('tch', 'teacher')
        tok = self.login('tch')
        self.assertEqual(self.call(tok, 'api_payment_create', method='post', data={'student': self.student.pk, 'amount': 10}).status_code, 403)
        self.assertEqual(self.call(tok, 'api_student', rival.pk).status_code, 404)
        self.assertNotIn('Secret', self.call(tok, 'api_students', q='Secret').content.decode())


class MenuApiTests(ApiBase):
    def test_menu_follows_the_persons_permissions(self):
        def pages(role):
            self.staff(f'menu-{role}', role)
            self.client.logout()
            r = self.call(self.login(f'menu-{role}'), 'api_menu')
            self.assertEqual(r.status_code, 200)
            return {e.get('url') for s in r.json()['sections'] for e in s['entries']}
        self.assertIn(reverse('student_list'), pages('school-admin'))
        self.assertNotIn(reverse('school_user_access'), pages('teacher'))
