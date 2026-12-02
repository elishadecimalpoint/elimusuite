"""Written exam / project components → the subject Mark used everywhere else."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from school.models import Mark, ComponentMark

Q2 = Decimal('0.01')
SPECIAL = ('X', 'Y')


class ComponentError(ValueError):
    pass


def _n(v):
    """30.00 → '30', 12.50 → '12.5'."""
    return format(Decimal(v).normalize(), 'f') if v is not None else ''


def out_of(exam, subject):
    """(written maximum, project maximum) for this subject in this exam: the subject teacher's 'out of', else the exam default."""
    from .models import SubjectOutOf
    o = SubjectOutOf.objects.filter(examination=exam, subject=subject).first() if subject is not None else None
    return ((o.written_out_of if o and o.written_out_of else exam.maximum_marks),
            (o.project_out_of if o and o.project_out_of else exam.project_maximum))


def recompute_subject(exam, subject):
    """Re-convert every learner's raw marks after the subject's 'out of' changes."""
    n = 0
    for c in ComponentMark.objects.filter(examination=exam, subject=subject, status=''):
        save_entry(exam, c.student, subject, c.written, c.project, '', c.teacher)
        n += 1
    return n


def parse_value(raw, maximum, label):
    """'' → None; 'X'/'Y' → special code; otherwise a Decimal within 0..maximum."""
    raw = ('' if raw is None else str(raw)).strip()
    if raw == '':
        return None
    if raw.upper() in SPECIAL:
        return raw.upper()
    try:
        v = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ComponentError(f'{label}: “{raw}” is not a number (use a number, X for absent or Y for irregularity).')
    if not v.is_finite() or v < 0 or v > maximum:
        raise ComponentError(f'{label}: must be between 0 and {maximum}.')
    return v.quantize(Q2, rounding=ROUND_HALF_UP)


def combined_percent(exam, written, project, subject=None):
    """Weighted percentage from the components entered (each converted from its own 'out of').
    A missing component in a 'both' exam uses the other one alone."""
    w_max, p_max = out_of(exam, subject)
    parts = []
    if exam.component_mode in ('WRITTEN', 'BOTH') and written is not None:
        parts.append((written * 100 / Decimal(w_max), exam.written_weight if exam.component_mode == 'BOTH' else 100))
    if exam.component_mode in ('PROJECT', 'BOTH') and project is not None:
        parts.append((project * 100 / Decimal(p_max), exam.project_weight if exam.component_mode == 'BOTH' else 100))
    if not parts:
        return None
    total_w = sum(w for _, w in parts) or 1
    return sum(p * w for p, w in parts) / total_w


def save_entry(exam, student, subject, written=None, project=None, status='', teacher=None):
    """Store components and update the subject Mark. Returns 'saved', 'cleared' or 'special'."""
    if written in SPECIAL or project in SPECIAL:
        status = written if written in SPECIAL else project
        written = project = None
    if status in SPECIAL:
        ComponentMark.objects.update_or_create(examination=exam, student=student, subject=subject,
                                               defaults={'written': None, 'project': None, 'status': status, 'teacher': teacher})
        Mark.objects.update_or_create(examination=exam, student=student, subject=subject,
                                      defaults={'score': Decimal('0'), 'status': status, 'teacher': teacher,
                                                'remarks': 'Absent' if status == 'X' else 'Irregularity'})
        return 'special'
    pct = combined_percent(exam, written, project, subject)
    if pct is None:
        ComponentMark.objects.filter(examination=exam, student=student, subject=subject).delete()
        Mark.objects.filter(examination=exam, student=student, subject=subject).delete()
        return 'cleared'
    ComponentMark.objects.update_or_create(examination=exam, student=student, subject=subject,
                                           defaults={'written': written, 'project': project, 'status': '', 'teacher': teacher})
    # The subject Mark is stored on the exam's common scale so analysis, grading and report cards read it as a percentage.
    score = (pct * Decimal(exam.maximum_marks) / 100).quantize(Q2, rounding=ROUND_HALF_UP)
    w_max, p_max = out_of(exam, subject)
    if exam.component_mode == 'BOTH':
        remark = f'Written {_n(written) if written is not None else "–"}/{w_max}, project {_n(project) if project is not None else "–"}/{p_max} = {pct:.1f}%'
    elif exam.component_mode == 'PROJECT':
        remark = f'{_n(project)}/{p_max} = {pct:.1f}%' if p_max != exam.project_maximum else ''
    else:
        remark = f'{_n(written)}/{w_max} = {pct:.1f}%' if w_max != exam.maximum_marks else ''
    Mark.objects.update_or_create(examination=exam, student=student, subject=subject,
                                  defaults={'score': score, 'status': '', 'teacher': teacher, 'remarks': remark[:255]})
    return 'saved'
