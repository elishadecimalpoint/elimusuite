"""Opens every new page as an administrator, a parent and a learner to catch template and permission errors."""
from django.urls import reverse

from academics.tests import Base
from school.tenant import set_current_school_id, reset_current_school_id

FINANCE_PAGES = ['fleet_home', 'fleet_costs', 'fleet_income_list', 'fleet_vehicle_create', 'fleet_cost_create', 'overdue_fees', 'payment_plans', 'payment_plan_create', 'funds_home',
                 'fund_transaction_create', 'leases_home']
SCHOOL_PAGES = ['meetings_home', 'surveys_home', 'consents_home', 'lesson_attendance_home', 'lesson_attendance_report', 'coverage_home', 'coverage_overview', 'comment_bank', 'badges_home',
                'badge_award', 'badge_awards', 'packaged_lessons', 'learning_tools', 'tutor_chats', 'appraisals_home', 'data_requests', 'activity_log', 'my_surveys']
PORTAL_PAGES = ['portal_meetings', 'portal_surveys', 'portal_consents', 'portal_lessons', 'portal_badges', 'portal_tools', 'portal_tutor']


class SmokeTests(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def _open_all(self, names):
        for name in names:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 200, f'{name} -> {r.status_code}')

    def test_finance_pages_render_for_bursar(self):
        self.staff('bursar_smoke0', 'bursar')
        self._open_all(FINANCE_PAGES)

    def test_school_pages_render_for_school_admin(self):
        self.staff('admin_smoke', 'school-admin')
        self._open_all(SCHOOL_PAGES)

    def test_portal_pages_render_for_parent_and_learner(self):
        for user in (self.parent_user, self.student_user):
            self.client.force_login(user)
            for name in PORTAL_PAGES:
                r = self.client.get(reverse(name))
                self.assertEqual(r.status_code, 200, f'{name} as {user.username} -> {r.status_code}')

    def test_sidebar_links_for_each_audience(self):
        self.staff('bursar_smoke', 'bursar')
        html = self.client.get(reverse('dashboard')).content.decode()
        for url in (reverse('fleet_home'), reverse('overdue_fees'), reverse('funds_home'), reverse('leases_home')):
            self.assertIn(url, html)
        self.client.force_login(self.parent_user)
        html = self.client.get(reverse('portal_home')).content.decode()
        for url in (reverse('portal_meetings'), reverse('portal_consents'), reverse('portal_surveys')):
            self.assertIn(url, html)
