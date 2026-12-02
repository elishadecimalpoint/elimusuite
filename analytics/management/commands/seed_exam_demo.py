"""Demo exam data for analytics: Grade 10 (Yellow, Blue, Green), CBC senior subjects, four exams. Test databases only."""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError

from school.models import SchoolProfile, AcademicYear, Term, ClassLevel, Stream, Subject, Student, Examination, Mark, StaffMember
from school.tenant import set_current_school_id, reset_current_school_id
from analytics.components import save_entry
from analytics.engine import settings_for
from analytics.models import SubjectAllocation, PerformanceTarget, ClassPaperRule

# (code, name, difficulty, optional)
SUBJECTS = [('ENG', 'English', 2.0, False), ('KIS', 'Kiswahili', 4.0, False), ('MAT', 'Core Mathematics', -8.0, False),
            ('CSL', 'Community Service Learning', 9.0, False), ('BIO', 'Biology', -2.0, True), ('CHE', 'Chemistry', -6.0, True),
            ('PHY', 'Physics', -5.0, True), ('GEO', 'Geography', 1.0, True), ('BST', 'Business Studies', 5.0, True), ('CMP', 'Computer Studies', 3.0, True)]
FIRST_F = ['Neema', 'Imani', 'Zuri', 'Shani', 'Wema', 'Nuru', 'Pendo', 'Furaha', 'Sifa', 'Rehema', 'Zawadi', 'Malaika', 'Upendo', 'Tabasamu', 'Hawa', 'Jamila', 'Makena']
FIRST_M = ['Tumaini', 'Baraka', 'Jabali', 'Amani', 'Juma', 'Bahati', 'Kito', 'Hodari', 'Shujaa', 'Faraji', 'Rashidi', 'Kamau', 'Nyota', 'Tajiri', 'Simba', 'Dalmas', 'Erick']
LAST = ['Wafula', 'Nyambura', 'Koech', 'Onyango', 'Mwende', 'Kibet', 'Atieno', "Ndung'u", 'Jepchirchir', 'Makori', 'Wairimu', 'Odera', 'Chelangat', 'Muriuki', 'Akoth', 'Langat']
TEACHERS = ['Mr. Dennis Omollo', 'Mrs. Faith Nyokabi', 'Mr. Victor Kiplagat', 'Ms. Lydia Moraa', 'Mr. Hassan Abdi', 'Mrs. Carol Wanjala',
            'Mr. Patrick Mutiso', 'Ms. Esther Cherono', 'Mr. Collins Owino', 'Mrs. Joyce Nduta']


class Command(BaseCommand):
    help = 'Add demo exam data (Grade 10) to the ElimuAcademy demo school for exam analytics.'

    def handle(self, *args, **opts):
        school = SchoolProfile.objects.filter(name='ElimuAcademy').first()
        if not school:
            raise CommandError('Run seed_demo first.')
        token = set_current_school_id(school.pk)
        try:
            level = ClassLevel.objects.filter(name='Grade 10').first() or ClassLevel.objects.create(name='Grade 10', level_type='SENIOR')
            if Examination.objects.filter(class_level=level).exists():
                self.stdout.write('Grade 10 demo exams already exist.')
                return
            rnd = random.Random(2028)
            year = AcademicYear.objects.filter(is_current=True).first() or AcademicYear.objects.first()
            terms = list(Term.objects.filter(academic_year=year).order_by('start_date'))
            streams = [Stream.objects.get_or_create(class_level=level, name=n)[0] for n in ('Yellow', 'Blue', 'Green')]
            subjects = []
            for code, name, diff, optional in SUBJECTS:
                s = Subject.objects.filter(name=name).first() or Subject.objects.create(name=name, code=code)
                s.class_level.add(level)
                subjects.append((s, diff, optional))
            teachers = [StaffMember.objects.filter(full_name=n).first() or StaffMember.objects.create(full_name=n, staff_number=f'TSC-{5100 + i}', role='Teacher')
                        for i, n in enumerate(TEACHERS)]
            for si, st in enumerate(streams):
                for i, (s, _, _) in enumerate(subjects):
                    SubjectAllocation.objects.create(stream=st, subject=s, teacher=teachers[(i + si) % len(teachers)])
            bias = {streams[0].pk: 4, streams[1].pk: 0, streams[2].pk: -3}
            learners, n = [], 0
            for st in streams:
                for k in range(32):
                    n += 1
                    female = n % 2 == 1
                    first = (FIRST_F if female else FIRST_M)[(n * 5) % 17]
                    stu = Student.objects.create(admission_number=f'EA/2026/{n:03d}', first_name=first, last_name=LAST[(n * 7) % len(LAST)],
                                                 gender='F' if female else 'M', class_level=level, stream=st)
                    pathway = ['STEM', 'SOCIAL', 'STEM'][n % 3]
                    learners.append((stu, rnd.gauss(57, 12) + bias[st.pk], rnd.gauss(0, 2.4), pathway))
            plan = [('Opener', 0, 8, 'OPENER', 'WRITTEN'), ('Mid-term', 0, 45, 'MIDTERM', 'BOTH'), ('End-term', 0, 80, 'ENDTERM', 'BOTH'), ('Opener', 1, 8, 'OPENER', 'WRITTEN')]
            exams = []
            for name, ti, offset, series, mode in plan:
                term = terms[min(ti, len(terms) - 1)]
                exams.append(Examination.objects.create(name=f'{name} {term.name}', series=series, academic_year=year, term=term, class_level=level,
                                                        date=term.start_date + timedelta(days=offset), maximum_marks=100, component_mode=mode,
                                                        written_weight=70, project_weight=30, project_maximum=50))
            stem = {'Biology', 'Chemistry', 'Physics', 'Computer Studies'}
            social = {'Geography', 'Business Studies', 'Biology'}
            for ei, ex in enumerate(exams):
                for stu, ability, growth, pathway in learners:
                    for si, (s, diff, optional) in enumerate(subjects):
                        if optional and s.name not in (stem if pathway == 'STEM' else social):
                            continue
                        teacher = teachers[si % len(teachers)]
                        if rnd.random() < 0.004:
                            Mark.objects.create(examination=ex, student=stu, subject=s, score=Decimal('0'), status='X', remarks='Absent', teacher=teacher)
                            continue
                        pct = max(4, min(98, ability + diff + growth * ei + rnd.gauss(0, 7) + ei * 0.8))
                        if ex.component_mode == 'BOTH':
                            written = Decimal(round(max(2, min(100, pct + rnd.gauss(-2, 5)))))
                            project = Decimal(round(max(5, min(50, (pct + rnd.gauss(6, 6)) / 2))))
                            save_entry(ex, stu, s, written, project, teacher=teacher)
                        else:
                            Mark.objects.create(examination=ex, student=stu, subject=s, score=Decimal(round(pct)), teacher=teacher)
            cfg = settings_for(school)
            cfg.best_n_subjects = 7
            cfg.save()
            cfg.compulsory_subjects.set([s for s, _, _ in subjects if s.name in ('English', 'Kiswahili', 'Core Mathematics')])
            PerformanceTarget.objects.create(class_level=level, subject=None, target_points=Decimal('5.0'))
            rule = ClassPaperRule.objects.create(class_level=level, papers_to_sit=7, min_papers_ranked=5)
            rule.compulsory_subjects.set([s for s, _, _ in subjects if s.name in ('English', 'Kiswahili', 'Core Mathematics', 'Community Service Learning')])
            g7 = ClassLevel.objects.filter(name='Grade 7').first()
            if g7 and not ClassPaperRule.objects.filter(class_level=g7).exists():
                ClassPaperRule.objects.create(class_level=g7, papers_to_sit=9, min_papers_ranked=7)
            self.stdout.write(self.style.SUCCESS(f'Created Grade 10 (Yellow, Blue, Green) with {len(learners)} learners, {len(subjects)} subjects and {len(exams)} exams.'))
        finally:
            reset_current_school_id(token)
