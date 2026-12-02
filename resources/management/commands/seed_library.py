"""Create a demo resource library (collections with small generated PDF files). Safe to run once on a fresh install."""
import io
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from resources.models import Collection, ResourceFile, LibrarySettings

SUBJECTS_SENIOR = ['Mathematics', 'English', 'Kiswahili', 'Biology', 'Chemistry', 'Physics', 'History', 'Geography', 'CRE', 'Business Studies']
SUBJECTS_JUNIOR = ['Mathematics', 'English', 'Kiswahili', 'Integrated Science', 'Social Studies', 'Pre-Technical Studies', 'Agriculture', 'CRE']
SUBJECTS_PRIMARY = ['Mathematics', 'English', 'Kiswahili', 'Science & Technology', 'Social Studies', 'CRE', 'Creative Arts']


def demo_pdf(title, subject):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont('Helvetica-Bold', 16)
    c.drawString(60, 780, title[:70])
    c.setFont('Helvetica', 12)
    c.drawString(60, 755, subject)
    c.drawString(60, 720, 'Demo file created by ElimuSuite seed_library. Replace with your real resource.')
    for i in range(1, 9):
        c.drawString(60, 690 - i * 26, f'{i}. Sample question {i} ......................................................... ({i + 1} marks)')
    c.showPage()
    c.save()
    return buf.getvalue()


class Command(BaseCommand):
    help = 'Create demo collections in the shared resource library.'

    def add_arguments(self, parser):
        parser.add_argument('--year', type=int, default=timezone.localdate().year + 1)

    def handle(self, *args, **opts):
        if Collection.objects.filter(school__isnull=True).exists():
            self.stdout.write('Library already has shared collections; nothing done.')
            return
        cfg = LibrarySettings.load()
        cfg.library_name, cfg.tagline, cfg.whatsapp = 'ElimuSuite Repository', 'CBC · CBE · 8-4-4 learning resources', '+254728907096'
        cfg.save()
        y = opts['year']
        spec = []
        for lvl, subj in [('G10', SUBJECTS_SENIOR[:8]), ('G9', SUBJECTS_JUNIOR), ('G8', SUBJECTS_JUNIOR), ('G7', SUBJECTS_JUNIOR),
                          ('G6', SUBJECTS_PRIMARY), ('G5', SUBJECTS_PRIMARY[:5]), ('G4', SUBJECTS_PRIMARY[:5]), ('PP2', ['Language', 'Mathematics', 'Environmental']),
                          ('PP1', ['Language', 'Mathematics', 'Environmental'])]:
            label = {'PP1': 'PP1', 'PP2': 'PP2'}.get(lvl, f'Grade {lvl[1:]}')
            spec.append(('EXAM', lvl, f'{y} {label} Exams – Terms 1, 2 & 3', 0, 'MEMBERS', subj, lvl in ('G10', 'G9')))
            spec.append(('NOTES', lvl, f'{y} {label} Revision Notes', 0, 'MEMBERS', subj, lvl == 'G10'))
            spec.append(('SCHEME', lvl, f'{label} Schemes of Work {y}', 0, 'MEMBERS', subj[:4], False))
            spec.append(('LESSON_PLAN', lvl, f'{y} {label} Lesson Plans', 0, 'MEMBERS', subj[:4], False))
            if lvl.startswith('G') and int(lvl[1:]) <= 10:
                spec.append(('ASSIGNMENT', lvl, f'{y} {label} Holiday Assignments', 0, 'FREE', subj[:3], False))
            if lvl in ('G10', 'G9', 'G8', 'G7', 'G4'):
                spec.append(('TOPICAL', lvl, f'{label} Topical Questions and Answers', 0, 'MEMBERS', subj[:5], False))
        spec += [
            ('EXAM', 'F4', f'{y} Form 4 Term Exams', 0, 'MEMBERS', SUBJECTS_SENIOR, True),
            ('MOCK', 'F4', f'{y} Form 4 County Mocks', 0, 'MEMBERS', SUBJECTS_SENIOR, True),
            ('MOCK', 'F4', f'{y - 1} County Mocks', 0, 'MEMBERS', SUBJECTS_SENIOR[:6], False),
            ('PAST_PAPER', 'F4', f'{y - 1} KCSE KNEC Past Papers & Reports', 0, 'FREE', SUBJECTS_SENIOR, True),
            ('PAST_PAPER', 'G9', f'{y - 1} KNEC KJSEA Past Papers', 0, 'FREE', SUBJECTS_JUNIOR[:5], True),
            ('PAST_PAPER', 'G6', f'{y - 1} KNEC KPSEA Past Papers', 0, 'FREE', SUBJECTS_PRIMARY[:5], True),
            ('GUIDE', 'F4', 'KCSE English Setbook Guides', 0, 'MEMBERS', ['A Doll\'s House', 'The Samaritan', 'Fathers of Nations'], False),
            ('GUIDE', 'F4', 'KCSE Kiswahili Mwongozo', 0, 'MEMBERS', ['Bembea ya Maisha', 'Mapambazuko ya Machweo'], False),
            ('BOOKLET', 'F4', 'Form 4 Booklets – Questions & Answers', 0, 'MEMBERS', SUBJECTS_SENIOR[:6], False),
            ('CURRICULUM', 'G11', f'{y} Grade 11 Curriculum Designs', 0, 'FREE', SUBJECTS_SENIOR[:6], True),
            ('NOTES', 'G11', f'{y} Grade 11 Notes – Terms 1, 2 & 3', 0, 'MEMBERS', SUBJECTS_SENIOR[:6], True),
            ('SCHEME', 'G11', f'{y} Grade 11 CBE Schemes of Work', 0, 'MEMBERS', SUBJECTS_SENIOR[:6], False),
            ('LESSON_PLAN', 'G11', f'Grade 11 Lesson Plans – {y}', 0, 'MEMBERS', SUBJECTS_SENIOR[:6], False),
            ('RECORD', 'G10', f'Grade 10 Records of Work – Terms 1–3', 0, 'MEMBERS', SUBJECTS_SENIOR[:4], False),
            ('ASSESSMENT', 'G10', 'Grade 10 SBA Performance Tasks and Portfolio', 3, 'MEMBERS', SUBJECTS_SENIOR[:4], False),
            ('OTHER', 'ALL', 'Senior School Timetable – How to Create', 0, 'FREE', ['Guide'], False),
            # archives
            ('EXAM', 'G9', f'{y - 2} Grade 9 Term 1 2 3 Exams', 0, 'MEMBERS', SUBJECTS_JUNIOR[:4], False),
            ('SCHEME', 'G8', f'{y - 2} Grade 8 Schemes of Work', 0, 'MEMBERS', SUBJECTS_JUNIOR[:4], False),
            ('MOCK', 'F4', f'{y - 3} County Mocks', 0, 'FREE', SUBJECTS_SENIOR[:4], False),
        ]
        now = timezone.now()
        n_files = 0
        for i, (rtype, level, title, term, access, subjects, featured) in enumerate(spec):
            year = int(title[:4]) if title[:4].isdigit() else y
            c = Collection.objects.create(title=title, rtype=rtype, level=level, year=year, term=term, access=access, featured=featured,
                                          summary=f'{len(subjects)} subjects' + (' with marking schemes' if rtype in ('EXAM', 'MOCK', 'PAST_PAPER') else ''),
                                          view_count=(len(spec) - i) * 7)
            for j, s in enumerate(subjects):
                kinds = [('PAPER', f'{s} – Paper'), ('SCHEME', f'{s} – Marking scheme')] if rtype in ('EXAM', 'MOCK', 'PAST_PAPER', 'TOPICAL') else [('NOTES', s)]
                for k, (kind, t) in enumerate(kinds):
                    data = demo_pdf(f'{title}: {t}', s)
                    f = ResourceFile(collection=c, title=t, subject=s, kind=kind, size=len(data), order=j * 2 + k,
                                     free_preview=(access == 'MEMBERS' and j == 0 and k == 0), download_count=(len(subjects) - j) * 3)
                    f.file.save(f'{c.slug}-{j}-{k}.pdf', ContentFile(data), save=True)
                    n_files += 1
            Collection.objects.filter(pk=c.pk).update(updated_at=now - timedelta(days=i))
        self.stdout.write(self.style.SUCCESS(f'Created {len(spec)} collections and {n_files} demo files.'))
