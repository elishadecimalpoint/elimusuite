from django.urls import reverse

from academics.tests import Base
from analytics.tests import AnalyticsBase


class PrintoutTests(AnalyticsBase):
    def test_class_list_pdf_and_excel_by_stream_and_class(self):
        self.staff('dos1', 'dos')
        url = reverse('class_lists')
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(url, {'go': 1, 'scope': 'stream', 'stream': self.east.pk, 'cols': ['adm', 'name', 'phone'], 'blanks': 3, 'blank_title': 'CAT', 'format': 'pdf'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        r = self.client.get(url, {'go': 1, 'scope': 'class', 'level': self.f3.pk, 'split': '1', 'format': 'excel'})
        self.assertIn('spreadsheetml', r['Content-Type'])
        from openpyxl import load_workbook
        from io import BytesIO
        wb = load_workbook(BytesIO(r.content))
        self.assertEqual(len(wb.sheetnames), 2)   # East and West

    def test_teacher_cannot_print_class_lists(self):
        self.staff('t', 'teacher')
        self.assertEqual(self.client.get(reverse('class_lists')).status_code, 403)

    def test_report_forms_term_for_stream_and_exam_for_one_learner(self):
        self.staff('p', 'principal')
        url = reverse('report_forms')
        self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.post(url, {'kind': 'term', 'scope': 'stream', 'stream': self.stream.pk, 'term': self.term.pk, 'create_missing': '1'})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        from pypdf import PdfReader
        from io import BytesIO
        self.assertGreaterEqual(len(PdfReader(BytesIO(r.content)).pages), 4)   # two learners × 2 pages
        r = self.client.post(url, {'kind': 'exam', 'scope': 'student', 'q': 'A1', 'exam': self.mid.pk})
        self.assertEqual(r['Content-Type'], 'application/pdf')
        r = self.client.post(url, {'kind': 'exam', 'scope': 'class', 'level': self.f3.pk, 'exam': self.mid.pk})
        self.assertEqual(r['Content-Type'], 'application/pdf')
