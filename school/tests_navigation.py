"""Grouped dropdown navigation and the lively dashboard."""
from django.urls import reverse

from academics.tests import Base
from school.models import ClassLevel, Stream, Student
from school.navigation import SECTIONS, build_sections
from school.tenant import set_current_school_id, reset_current_school_id

TITLES = ['Teaching', 'People', 'Welfare & boarding', 'Fees', 'Transport', 'Payroll', 'Accounts', 'Stores', 'School', 'Platform']


class NavigationTests(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def test_the_ten_sections_exist_in_order(self):
        self.assertEqual([s.title for s in SECTIONS], TITLES)

    def titles(self, user):
        from school.access_control import PERMISSIONS
        return [s['title'] for s in build_sections(user, self.flags_of(user), 'dashboard')]

    def flags_of(self, user):
        self.client.force_login(user)
        return self.client.get(reverse('dashboard')).context['user_permissions']

    def test_each_role_sees_only_its_sections(self):
        teacher = self.staff('nav_teacher', 'teacher')
        t = self.titles(teacher)
        self.assertIn('Teaching', t)
        for hidden in ('Payroll', 'Accounts', 'Platform', 'Fees'):
            self.assertNotIn(hidden, t)
        bursar = self.staff('nav_bursar', 'bursar')
        b = self.titles(bursar)
        for shown in ('Fees', 'Accounts', 'Payroll'):
            self.assertIn(shown, b)
        self.assertNotIn('Platform', b)

    def test_superuser_sees_platform_and_everything(self):
        from django.contrib.auth import get_user_model
        su = get_user_model().objects.create_superuser('nav_root', 'r@example.com', 'Pass12345!x')
        self.assertEqual(self.titles(su), TITLES)

    def test_sidebar_is_dropdowns_and_current_section_opens(self):
        self.staff('nav_bursar2', 'bursar')
        html = self.client.get(reverse('payment_list')).content.decode()
        self.assertIn('<details class="es-navgroup es-sec es-tone-amber" data-key="fees" open>', html)
        self.assertIn('<details class="es-navgroup es-sec es-tone-blue" data-key="people" >', html)   # not the current section, so closed
        self.assertIn('aria-current="page"', html)

    def test_school_admin_still_cannot_see_finance_links(self):
        self.staff('nav_admin', 'school-admin')
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertNotIn('>Payments<', html)
        self.assertNotIn('Recorded fee balance', html)
        self.assertNotIn('Fee balance', html)

    def test_portal_users_keep_their_simple_menu(self):
        self.client.force_login(self.parent_user)
        html = self.client.get(reverse('portal_home')).content.decode()
        self.assertNotIn('es-sec', html)
        self.assertIn(reverse('portal_fees'), html)


class DashboardTests(Base):
    def setUp(self):
        self.tok = set_current_school_id(self.school.pk)

    def tearDown(self):
        reset_current_school_id(self.tok)

    def test_class_tiles_show_active_counts_in_school_order(self):
        for name, lt in (('Baby Class', 'PP'), ('Year 2', 'TERTIARY')):
            ClassLevel.objects.create(name=name, level_type=lt)
        self.staff('dash_admin', 'principal')
        page = self.client.get(reverse('dashboard'))
        stats = page.context['class_stats']
        names = [c.name for c in stats]
        self.assertEqual(names, sorted(names, key=lambda n: __import__('school.cbc', fromlist=['sort_key']).sort_key(n)))
        self.assertLess(names.index('Baby Class'), names.index('Year 2'))
        mine = next(c for c in stats if c.pk == self.level.pk)
        self.assertEqual(mine.student_total, Student.objects.filter(class_level=self.level, status='ACTIVE').count())
        self.assertContains(page, f'?class={self.level.pk}')
        self.assertContains(page, 'Learners by class')

    def test_sections_dropdown_tiles_and_greeting(self):
        self.staff('dash_bursar', 'bursar')
        page = self.client.get(reverse('dashboard'))
        self.assertContains(page, 'data-bs-toggle="dropdown"')
        self.assertContains(page, 'dropdown-item')
        self.assertContains(page, 'Vehicles (fuel &amp; repairs)')
        self.assertRegex(page.content.decode(), r'Good (morning|afternoon|evening), ')

    def test_class_tile_links_filter_the_learner_list(self):
        self.staff('dash_admin2', 'principal')
        r = self.client.get(reverse('student_list') + f'?class={self.level.pk}')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, self.student.last_name)
