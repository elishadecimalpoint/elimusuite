import re
from datetime import date

from django.urls import reverse

from academics.tests import Base
from school.models import AcademicYear, SchoolProfile, Term
from school.tenant import reset_current_school_id, set_current_school_id


class TermSetupTests(Base):
    def setUp(self):
        super().setUp()
        self.staff('termadmin', 'school-admin')

    def mkyear(self, name, start, end, current=False, school=None):
        token = set_current_school_id((school or self.school).pk)
        try:
            return AcademicYear.objects.create(name=name, start_date=start, end_date=end, is_current=current)
        finally:
            reset_current_school_id(token)

    def year_options(self, html):
        select = re.search(r'<select[^>]*name="academic_year".*?</select>', html, re.S).group(0)
        return re.findall(r'<option value="(\d*)"([^>]*)>([^<]*)</option>', select)

    def test_year_dropdown_lists_the_schools_years_and_preselects_current(self):
        y1 = self.mkyear('Probe 2031', date(2031, 1, 6), date(2031, 11, 28))
        y2 = self.mkyear('Probe 2032', date(2032, 1, 6), date(2032, 11, 28), current=True)
        other = SchoolProfile.objects.create(name='Another school', status='ACTIVE', payment_status='VERIFIED')
        self.mkyear('Their 2033', date(2033, 1, 6), date(2033, 11, 28), school=other)
        r = self.client.get(reverse('academic_record_create', args=['terms']))
        self.assertEqual(r.status_code, 200)
        opts = self.year_options(r.content.decode())
        labels = ' | '.join(o[2] for o in opts)
        self.assertIn('Probe 2031', labels)
        self.assertIn('Probe 2032', labels)
        self.assertNotIn('Their 2033', labels)                                   # never another school's year
        selected = [o for o in opts if 'selected' in o[1]]
        self.assertEqual([o[0] for o in selected], [str(y2.pk)])                  # the current year is preselected
        self.assertContains(r, 'value="Term 1"')                                  # next free term name is suggested

    def test_year_in_the_link_is_preselected_and_next_term_suggested(self):
        y1 = self.mkyear('Probe 2034', date(2034, 1, 6), date(2034, 11, 28))
        self.mkyear('Probe 2035', date(2035, 1, 6), date(2035, 11, 28), current=True)
        token = set_current_school_id(self.school.pk)
        try:
            Term.objects.create(academic_year=y1, name='Term 1', start_date=date(2034, 1, 6), end_date=date(2034, 4, 4))
        finally:
            reset_current_school_id(token)
        r = self.client.get(reverse('academic_record_create', args=['terms']) + f'?year={y1.pk}')
        opts = self.year_options(r.content.decode())
        self.assertEqual([o[0] for o in opts if 'selected' in o[1]], [str(y1.pk)])
        self.assertContains(r, 'value="Term 2"')

    def test_new_year_leads_straight_to_adding_its_terms(self):
        r = self.client.post(reverse('academic_record_create', args=['years']),
                             {'name': 'Probe 2036', 'start_date': '2036-01-06', 'end_date': '2036-11-28', 'is_current': 'on'})
        token = set_current_school_id(self.school.pk)
        try:
            year = AcademicYear.objects.get(name='Probe 2036')
        finally:
            reset_current_school_id(token)
        self.assertRedirects(r, reverse('academic_record_create', args=['terms']) + f'?year={year.pk}')
        page = self.client.get(r['Location'])
        self.assertEqual([o[0] for o in self.year_options(page.content.decode()) if 'selected' in o[1]], [str(year.pk)])
        saved = self.client.post(reverse('academic_record_create', args=['terms']),
                                 {'academic_year': year.pk, 'name': 'Term 1', 'start_date': '2036-01-06', 'end_date': '2036-04-04'})
        self.assertRedirects(saved, reverse('academic_setup'))
        token = set_current_school_id(self.school.pk)
        try:
            self.assertEqual(Term.objects.filter(academic_year=year).count(), 1)
        finally:
            reset_current_school_id(token)

    def test_setup_page_shows_terms_per_year_with_add_term_button(self):
        y = self.mkyear('Probe 2037', date(2037, 1, 6), date(2037, 11, 28))
        html = self.client.get(reverse('academic_setup')).content.decode()
        self.assertIn(reverse('academic_record_create', args=['terms']) + f'?year={y.pk}', html)

    def test_term_dates_outside_the_year_are_refused(self):
        y = self.mkyear('Probe 2038', date(2038, 1, 6), date(2038, 11, 28))
        r = self.client.post(reverse('academic_record_create', args=['terms']),
                             {'academic_year': y.pk, 'name': 'Term 1', 'start_date': '2037-12-01', 'end_date': '2038-04-04'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'must fall within the selected academic year')


class AssetVersionTests(Base):
    def test_stylesheet_and_script_addresses_carry_the_version_and_cache_is_fresh(self):
        from django.conf import settings
        self.staff('assetadmin', 'school-admin')
        html = self.client.get('/').content.decode()
        v = settings.ASSET_VERSION
        self.assertIn(f'/static/school/elimu.css?v={v}', html)
        self.assertIn(f'/static/school/legacy.css?v={v}', html)
        self.assertIn(f'/static/school/elimu.js?v={v}', html)
        sw = self.client.get('/sw.js')
        body = sw.content.decode()
        self.assertEqual(sw['Cache-Control'], 'no-cache')
        self.assertIn("const CACHE = 'elimusuite-v6'", body)
        self.assertIn("cache: 'no-cache'", body)
        self.assertNotIn('hit || fetch', body)
