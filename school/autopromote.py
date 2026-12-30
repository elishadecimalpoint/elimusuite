"""Automatic end-of-year promotion.

Every learner in a class moves up to the next class. The school's senior-most class (Grade 6, Grade 9 or Grade 12, set in
the school's settings) does not move up: its learners are placed in the alumni class "Class of <year>" and marked Completed.

Learners keep their stream: if the next class has no stream of the same name, one is created.
Next classes come from the CBC grade order (Baby Class … Grade 12), or from an active class progression rule when the school
has set one. Only ACTIVE learners move, so learners who have already completed, transferred or left are never touched.
"""
from django.db import transaction

from .cbc import TERTIARY_GRADES, allowed_grades, final_grade_for, level_type_for
from .models import AuditEvent, ClassLevel, ClassProgressionRule, Stream, Student, StudentPromotion


def alumni_name(year):
    return f'Class of {int(year)}'


def ladder(profile):
    """(class names that take part, lowest first and ending at the senior-most class, the senior-most class)."""
    final = final_grade_for(profile)
    if not final:
        return [], None
    grades = [g for g in allowed_grades(profile) if g not in TERTIARY_GRADES]
    if final not in grades:
        return [], final
    return grades[:grades.index(final) + 1], final


def build_plan(profile, year):
    """What an automatic promotion would do right now. Changes nothing."""
    names, final = ladder(profile)
    levels = {c.name: c for c in ClassLevel.objects.filter(name__in=names)}
    rules = {r.from_class_id: r.to_class for r in ClassProgressionRule.objects.filter(active=True).select_related('to_class')}
    rows = []
    for i, name in enumerate(names):
        level = levels.get(name)
        if level is None:
            continue
        count = Student.objects.filter(class_level=level, status='ACTIVE').count()
        if name == final:
            target, graduating = alumni_name(year), True
        else:
            rule = rules.get(level.id)
            target, graduating = (rule.to_class.name if rule else names[i + 1]), False
        rows.append({'level': level, 'from': name, 'to': target, 'count': count, 'graduating': graduating})
    return {'rows': rows, 'final': final, 'alumni': alumni_name(year), 'year': int(year),
            'total': sum(r['count'] for r in rows), 'graduating': sum(r['count'] for r in rows if r['graduating'])}


def run(profile, year, effective_date, user, academic_year=None):
    """Carry out the promotion in one transaction (all or nothing). Returns a summary."""
    plan = build_plan(profile, year)
    note = f'Automatic promotion {effective_date:%d %b %Y}'
    moved = graduated = streams_created = 0
    with transaction.atomic():
        # Take the list of learners for every class first, so nobody can be moved twice.
        work = []
        for row in plan['rows']:
            if row['count']:
                work.append((row, list(Student.objects.select_related('stream').filter(class_level=row['level'], status='ACTIVE'))))
        for row, students in work:
            if row['graduating']:
                target, _ = ClassLevel.objects.get_or_create(name=row['to'], defaults={'level_type': 'ALUMNI'})
            else:
                target = ClassLevel.objects.filter(name=row['to']).first() or ClassLevel.objects.create(name=row['to'], level_type=level_type_for(row['to']))
            target_streams = {s.name: s for s in target.streams.all()}
            for student in students:
                old_stream = student.stream
                new_stream = None
                if old_stream and not row['graduating']:
                    new_stream = target_streams.get(old_stream.name)
                    if new_stream is None:      # keep the learner in a stream of the same name in the new class
                        new_stream = Stream.objects.create(name=old_stream.name, class_level=target)
                        target_streams[old_stream.name] = new_stream
                        streams_created += 1
                StudentPromotion.objects.create(student=student, from_class=row['level'], from_stream=old_stream, to_class=target, to_stream=new_stream,
                                                effective_date=effective_date, academic_year=academic_year, notes=note, processed_by=user)
                student.class_level, student.stream = target, new_stream
                fields = ['class_level', 'stream', 'updated_at']
                if row['graduating']:
                    student.status = 'COMPLETED'
                    fields.append('status')
                student.save(update_fields=fields)
                AuditEvent.objects.create(user=user, action='PROMOTION', model_name='Student', object_reference=student.admission_number,
                                          details=(f'Completed {row["from"]}: placed in {target.name}' if row['graduating'] else f'Promoted from {row["from"]} to {target.name}') + ' (automatic)')
            if row['graduating']:
                graduated += len(students)
            else:
                moved += len(students)
    return {'moved': moved, 'graduated': graduated, 'streams_created': streams_created, 'alumni': plan['alumni']}
