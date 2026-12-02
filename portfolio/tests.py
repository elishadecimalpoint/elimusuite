import shutil
import tempfile
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image

from academics.tests import Base
from school.models import Student
from school.tenant import set_current_school_id, reset_current_school_id
from portfolio.models import PortfolioEntry, PortfolioFile

MEDIA = tempfile.mkdtemp()


def photo(name='p.png', size=(2400, 1200)):
    b = BytesIO()
    Image.new('RGB', size, (20, 120, 200)).save(b, 'PNG')
    return SimpleUploadedFile(name, b.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=MEDIA)
class PortfolioTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def ctx(self):
        class C:
            def __enter__(s):
                s.t = set_current_school_id(self.school.pk)

            def __exit__(s, *a):
                reset_current_school_id(s.t)
        return C()

    def test_group_upload_shrinks_photo_and_parent_sees_shared_only(self):
        self.staff('tch', 'teacher')
        url = reverse('portfolio_add') + f'?class_level={self.level.pk}'
        self.assertContains(self.client.get(url), 'Baraka')
        r = self.client.post(url, {'class_level': self.level.pk, 'students': [self.student.pk, self.other.pk], 'subject': self.maths.pk,
                                   'title': 'Water filter model', 'level': 'ME', 'date': '2028-02-01', 'share_with_parents': 'on',
                                   'files': [photo(), SimpleUploadedFile('w.pdf', b'%PDF-1.4 test', content_type='application/pdf')]})
        self.assertEqual(r.status_code, 302)
        with self.ctx():
            self.assertEqual(PortfolioEntry.objects.count(), 2)
            self.assertEqual(PortfolioFile.objects.count(), 4)
            img = PortfolioFile.objects.filter(kind='IMAGE').first()
            with img.file.open('rb') as fh:
                self.assertLessEqual(max(Image.open(fh).size), 1600)
            PortfolioEntry.objects.create(student=self.student, title='Private note', share_with_parents=False)
        page = self.client.get(reverse('portfolio_learner', args=[self.student.pk]))
        self.assertContains(page, 'Water filter model')
        self.assertContains(page, 'Private note')
        self.assertEqual(self.client.get(reverse('portfolio_file', args=[img.pk])).status_code, 200)
        self.assertTrue(self.client.get(reverse('portfolio_pdf', args=[self.student.pk])).content.startswith(b'%PDF'))
        # the parent sees only shared items of their own child
        self.client.force_login(self.parent_user)
        page = self.client.get(reverse('portfolio_learner', args=[self.student.pk]))
        self.assertContains(page, 'Water filter model')
        self.assertNotContains(page, 'Private note')
        self.assertEqual(self.client.get(reverse('portfolio_learner', args=[self.other.pk])).status_code, 403)
        other_img = PortfolioFile.all_objects.filter(entry__student=self.other, kind='IMAGE').first()
        self.assertEqual(self.client.get(reverse('portfolio_file', args=[other_img.pk])).status_code, 404)

    def test_rejects_bad_files_and_delete_keeps_shared_file(self):
        self.staff('tch2', 'teacher')
        url = reverse('portfolio_add') + f'?class_level={self.level.pk}'
        r = self.client.post(url, {'class_level': self.level.pk, 'students': [self.student.pk], 'title': 'Bad', 'date': '2028-02-01',
                                   'files': [SimpleUploadedFile('x.exe', b'MZ...')]})
        self.assertContains(r, 'only photos')
        self.client.post(url, {'class_level': self.level.pk, 'students': [self.student.pk, self.other.pk], 'title': 'Shared', 'date': '2028-02-01',
                               'files': [photo()]})
        with self.ctx():
            e = PortfolioEntry.objects.get(student=self.student, title='Shared')
            name = e.files.first().file.name
        self.client.post(reverse('portfolio_delete', args=[e.pk]))
        from django.core.files.storage import default_storage
        self.assertTrue(default_storage.exists(name))  # still used by Amina's entry
        with self.ctx():
            e2 = PortfolioEntry.objects.get(student=self.other, title='Shared')
        self.client.post(reverse('portfolio_delete', args=[e2.pk]))
        self.assertFalse(default_storage.exists(name))

    def test_bursar_cannot_add(self):
        self.staff('bur', 'bursar')
        self.assertEqual(self.client.get(reverse('portfolio_add')).status_code, 403)
        self.assertEqual(self.client.get(reverse('portfolio_home')).status_code, 403)
