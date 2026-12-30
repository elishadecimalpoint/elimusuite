from django.contrib.auth import get_user_model
from django.urls import reverse

from academics.tests import Base, PW
from types import SimpleNamespace
from resources.access import access_summary as _acc


def access_summary(user):
    return _acc(SimpleNamespace(user=user))
from resources.models import LibrarySettings
from school.models import SchoolMembership

User = get_user_model()


class FreeTeacherAccessTests(Base):
    def setUp(self):
        super().setUp()
        from resources.models import LibrarySettings
        cfg = LibrarySettings.load()
        cfg.free_membership = False   # test the school-staff rule on its own (paid mode)
        cfg.save()

    def test_principal_and_dos_register_teachers_who_get_free_resources(self):
        for role in ('principal', 'dos', 'examination-officer', 'deputy-principal'):
            self.staff(f'lead-{role}', role)
            r = self.client.post(reverse('register_teacher'), {'full_name': f'Jane {role}', 'username': f'jane-{role}@school.example', 'email': '', 'phone': '',
                                                              'staff_number': f'TSC-{role}', 'department': 'Sciences', 'password': 'Elimu-pass-123'})
            self.assertEqual(r.status_code, 200, role)
            t = User.objects.get(username=f'jane-{role}@school.example')
            self.assertTrue(SchoolMembership.objects.filter(user=t, school=self.school).exists())
            self.assertTrue(access_summary(t)['member'])

    def test_teacher_cannot_register_and_learner_not_free(self):
        self.staff('plain', 'teacher')
        self.assertEqual(self.client.get(reverse('register_teacher')).status_code, 403)
        self.assertFalse(access_summary(self.student_user)['member'])

    def test_owner_can_turn_free_staff_access_off(self):
        u = self.staff('t2', 'teacher')
        self.assertTrue(access_summary(u)['member'])
        s = LibrarySettings.load()
        s.free_for_school_staff = False
        s.save()
        self.assertFalse(access_summary(u)['member'])
