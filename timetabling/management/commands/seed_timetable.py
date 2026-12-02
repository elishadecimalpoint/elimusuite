"""Demo timetable for ElimuAcademy built from the subject-teacher allocations, then generated."""
from django.core.management.base import BaseCommand, CommandError

from school.models import SchoolProfile, Term
from school.tenant import set_current_school_id, reset_current_school_id
from timetabling.models import Timetable, TTRoom, LessonCard
from timetabling.solver import generate
from timetabling.views import _apply_preset

# subject code -> (lessons per week, doubles, room)
LOAD = {'ENG': (5, 0, None), 'KIS': (5, 0, None), 'MAT': (6, 1, None), 'CSL': (2, 0, None), 'BIO': (4, 1, 'Biology Lab'),
        'CHE': (4, 1, 'Chemistry Lab'), 'PHY': (4, 1, 'Physics Lab'), 'GEO': (4, 0, None), 'BST': (4, 0, None), 'CMP': (4, 1, 'Computer Lab')}


class Command(BaseCommand):
    help = 'Create and generate a demo timetable for ElimuAcademy.'

    def add_arguments(self, parser):
        parser.add_argument('--seconds', type=int, default=20)

    def handle(self, *args, **opts):
        school = SchoolProfile.objects.filter(name='ElimuAcademy').first()
        if not school:
            raise CommandError('Run seed_demo first.')
        token = set_current_school_id(school.pk)
        try:
            from analytics.models import SubjectAllocation
            if Timetable.objects.exists():
                self.stdout.write('A timetable already exists.')
                return
            term = Term.objects.filter(is_current=True).first() or Term.objects.order_by('start_date').first()
            tt = Timetable.objects.create(name=f'{term.name} {term.academic_year.name} — Senior school' if term else 'Senior school timetable', term=term, academic_year=term.academic_year if term else None)
            _apply_preset(tt, 'SECONDARY')
            rooms = {}
            for name in {r for _, _, r in LOAD.values() if r}:
                rooms[name] = TTRoom.objects.get_or_create(name=name, defaults={'kind': 'Laboratory', 'capacity': 45})[0]
            for a in SubjectAllocation.objects.select_related('subject', 'stream', 'teacher'):
                per, dbl, room = LOAD.get((a.subject.code or '').upper(), (3, 0, None))
                c = LessonCard.objects.create(timetable=tt, subject=a.subject, teacher=a.teacher, per_week=per, doubles=dbl, room=rooms.get(room))
                c.streams.add(a.stream)
            res = generate(tt, time_limit=opts['seconds'], seed=7)
            self.stdout.write(self.style.SUCCESS(f"Timetable: {res['placed']}/{res['units']} blocks placed, complete={res['complete']} in {res['seconds']}s"))
        finally:
            reset_current_school_id(token)
