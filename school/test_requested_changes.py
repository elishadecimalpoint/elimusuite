from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from academics.tests import Base
from school.tenant import set_current_school_id, reset_current_school_id
from school.usernames import clean_email_username, stored_username
from stores.models import StoreItem
from transport import services


class RequestedChangesTests(Base):
    def test_username_must_be_a_complete_email(self):
        for bad in ('mary', 'mary@', 'mary@school', '@school.ac.ke'):
            with self.assertRaises(ValidationError):
                clean_email_username(bad)
        self.assertEqual(clean_email_username(' Mary@School.ac.ke '), 'mary@school.ac.ke')
        self.assertEqual(stored_username('admin'), 'admin')

    def test_list_of_items(self):
        self.staff('admin', 'school-admin')
        url = reverse('stores_add_list')
        self.assertContains(self.client.get(url), 'Save all items')
        data = {'form-TOTAL_FORMS': '3', 'form-INITIAL_FORMS': '0'}
        for i, name in enumerate(['Chalk', 'Rice', '']):
            data.update({f'form-{i}-name': name, f'form-{i}-category': 'OTHER', f'form-{i}-unit': 'pcs', f'form-{i}-opening_qty': '4' if name else ''})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        token = set_current_school_id(self.school.pk)
        try:
            self.assertEqual(StoreItem.objects.count(), 2)
            self.assertEqual(StoreItem.objects.get(name='Rice').quantity, Decimal('4'))
        finally:
            reset_current_school_id(token)
        self.assertContains(self.client.post(url, data), 'already listed')

    def test_item_cost_can_be_edited(self):
        self.staff('admin', 'school-admin')
        self.client.post(reverse('stores_home'), {'name': 'Chalk', 'category': 'OTHER', 'unit': 'box', 'reorder_level': '0', 'active': 'on',
                                                  'opening_qty': '10', 'opening_cost': '200'})
        token = set_current_school_id(self.school.pk)
        try:
            item = StoreItem.objects.get(name='Chalk')
        finally:
            reset_current_school_id(token)
        url = reverse('stores_home') + f'?edit={item.pk}'
        self.assertContains(self.client.get(url), 'Unit cost (KES)')
        self.client.post(url, {'name': 'Chalk', 'category': 'OTHER', 'unit': 'box', 'reorder_level': '0', 'active': 'on', 'unit_cost': '250'})
        token = set_current_school_id(self.school.pk)
        try:
            item.refresh_from_db()
            self.assertEqual((item.avg_cost, item.quantity), (Decimal('250'), Decimal('10')))
            self.assertTrue(item.movements.filter(notes__startswith='Unit cost changed').exists())
        finally:
            reset_current_school_id(token)

    def test_half_term_is_subtracted(self):
        self.assertEqual(services.term_days(self.term), 90)
        self.term.half_term_start, self.term.half_term_end = date(2028, 2, 16), date(2028, 2, 20)
        self.assertEqual(services.term_days(self.term), 85)
