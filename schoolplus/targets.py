"""Exam targets: a target mean score (percent) per subject, class and stream, compared with what an exam actually produced."""
from collections import defaultdict

from school.models import Mark
from .models import ExamTarget


def actual_means(exam):
    """({(stream_name, subject_name): mean percent}, {subject_name: mean percent for the whole class}, ids) for one exam."""
    cells, overall, ids = defaultdict(list), defaultdict(list), {}
    for m in Mark.objects.filter(examination=exam).exclude(status__in=('X', 'Y')).select_related('student__stream', 'subject'):
        pct = float(m.score) * 100 / exam.maximum_marks
        st = m.student.stream
        cells[(st.name if st else 'No stream', m.subject.name)].append(pct)
        overall[m.subject.name].append(pct)
        ids[m.subject.name] = m.subject_id
        if st:
            ids[('stream', st.name)] = st.pk
    mean = lambda v: sum(v) / len(v)
    return {k: mean(v) for k, v in cells.items()}, {k: mean(v) for k, v in overall.items()}, ids


def target_lookup(exam):
    """Function (stream_id or None, subject_id) -> target percent or None. A stream's own target wins over the class-wide one."""
    rows = list(ExamTarget.objects.filter(term=exam.term, class_level=exam.class_level))
    specific = {(r.stream_id, r.subject_id): float(r.target_percent) for r in rows}

    def get(stream_id, subject_id):
        if stream_id is not None and (stream_id, subject_id) in specific:
            return specific[(stream_id, subject_id)]
        return specific.get((None, subject_id))
    return get, bool(rows)
