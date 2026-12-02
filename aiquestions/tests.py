import json
import shutil
import tempfile
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from academics.tests import Base
from school.models import ClassLevel, Subject
from school.tenant import set_current_school_id, reset_current_school_id
from .models import QuestionSet, SourceChunk

MEDIA = tempfile.mkdtemp()

DESIGN = """## Strand 2.0: Mixtures, Elements and Compounds
Sub strand 2.1: Separation of mixtures
Specific learning outcomes
By the end of the sub strand, the learner should be able to:
a) identify methods of separating mixtures in daily life,
b) describe how filtration is used to separate an insoluble solid from a liquid,
c) explain the importance of separating mixtures.

A mixture is a combination of two or more substances that are not chemically combined.
Filtration is the method used to separate an insoluble solid from a liquid using a filter paper.
Evaporation is the process of heating a solution to remove the solvent and leave the solute.
Decantation is pouring off a liquid and leaving the solid that has settled at the bottom.
Sublimation is the change of a solid directly into a gas without becoming a liquid.
"""


def docx_bytes():
    import docx
    d = docx.Document()
    for line in DESIGN.splitlines():
        if line.startswith('## '):
            d.add_heading(line[3:], level=2)
        else:
            d.add_paragraph(line)
    b = BytesIO()
    d.save(b)
    return b.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class AIQuestionTests(Base):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        t = set_current_school_id(cls.school.pk)
        cls.sci = Subject.objects.create(name='Integrated Science', code='ISC')
        cls.sci.class_level.add(cls.level)
        reset_current_school_id(t)

    def upload(self):
        f = SimpleUploadedFile('isc-grade7-design.docx', docx_bytes(), content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        return self.client.post(reverse('aiq_upload'), {'rtype': 'CURRICULUM', 'level': self.level.pk, 'subject': self.sci.pk, 'file': f})

    def test_offline_generation_grounded_with_sources_then_import_and_pdf(self):
        self.staff('teach', 'teacher')
        self.upload()
        self.assertTrue(SourceChunk.objects.exists())
        r = self.client.get(reverse('aiq_home'), {'level': self.level.pk, 'subject': self.sci.pk})
        self.assertContains(r, 'isc-grade7-design')
        with mock.patch.dict('os.environ', {'AI_API_KEY': ''}):
            r = self.client.post(reverse('aiq_home'), {'action': 'generate', 'level': self.level.pk, 'subject': self.sci.pk, 'topic': 'separation of mixtures filtration',
                                                       'count': 8, 'kinds': ['SINGLE', 'SHORT', 'TRUE_FALSE', 'ESSAY']})
        t = set_current_school_id(self.school.pk)
        qs = QuestionSet.objects.get()
        reset_current_school_id(t)
        self.assertEqual(qs.provider, 'offline')
        self.assertTrue(qs.questions)
        texts = ' '.join(q['text'] + ' ' + str(q['correct']) for q in qs.questions)
        self.assertTrue(any(w in texts for w in ('Filtration', 'Evaporation', 'Decantation', 'Sublimation', 'filtration')))
        for q in qs.questions:
            self.assertTrue(q['source'])                      # every question cites the document
        r = self.client.get(reverse('aiq_set', args=[qs.pk]))
        self.assertContains(r, 'Source:')
        r = self.client.get(reverse('aiq_pdf', args=[qs.pk]))
        self.assertTrue(r.content.startswith(b'%PDF'))
        r = self.client.post(reverse('aiq_set', args=[qs.pk]), {'action': 'import', 'exam': ''})
        from academics.models import OnlineExam
        t = set_current_school_id(self.school.pk)
        exam = OnlineExam.objects.get()
        self.assertEqual(exam.questions.count(), len(qs.questions))
        reset_current_school_id(t)

    def test_ai_output_without_valid_source_is_dropped(self):
        self.staff('dos', 'dos')
        self.upload()
        reply = json.dumps({'questions': [
            {'type': 'SINGLE', 'text': 'Which method separates an insoluble solid from a liquid?', 'options': ['Filtration', 'Sublimation'], 'correct': [0], 'source': [1], 'basis': 'Filtration is the method'},
            {'type': 'SINGLE', 'text': 'Outside knowledge question', 'options': ['A', 'B'], 'correct': [0], 'source': [99]},
            {'type': 'SHORT', 'text': 'No source at all', 'correct': ['x']}], 'gap': ''})
        with mock.patch.dict('os.environ', {'AI_API_KEY': 'test'}), mock.patch('academics.ai.complete', return_value=reply) as m:
            self.client.post(reverse('aiq_home'), {'action': 'generate', 'level': self.level.pk, 'subject': self.sci.pk, 'topic': 'filtration', 'count': 3, 'engine': 'ai',
                                                   'kinds': ['SINGLE', 'SHORT']})
            prompt = m.call_args[0][0]
            self.assertIn('Filtration is the method', prompt)        # the document text is what the AI sees
            self.assertIn('STRICTLY', m.call_args[1]['system'])
        t = set_current_school_id(self.school.pk)
        qs = QuestionSet.objects.get()
        reset_current_school_id(t)
        self.assertEqual(qs.provider, 'ai')
        self.assertEqual(len(qs.questions), 1)

    def test_no_documents_no_questions_and_permissions(self):
        self.staff('lib', 'librarian')
        self.assertEqual(self.client.get(reverse('aiq_home')).status_code, 403)
        self.staff('t2', 'teacher')
        r = self.client.post(reverse('aiq_home'), {'action': 'generate', 'level': self.level.pk, 'subject': self.sci.pk, 'topic': 'anything'})
        self.assertContains(r, 'No curriculum design or notes')
