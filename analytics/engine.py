"""Exam analysis engine.

compute_exam(exam) returns a dict with the merit list (overall and stream positions), subject, stream, teacher and gender
analysis, grade distributions and, when a comparison exam exists, deviations and most improved / dropped learners.
Everything is computed from Mark rows (paper-mode exams already store a weighted subject mark).
"""
import statistics
from collections import Counter, OrderedDict, defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.core.cache import cache
from django.db.models import Count, Max

from school.models import Examination, Mark, Student, Subject, Stream
from .models import GradingScheme, AnalyticsSettings, SubjectAllocation, PerformanceTarget

D0 = Decimal('0')
Q2 = Decimal('0.01')
Q3 = Decimal('0.001')
LEVEL_DEFAULT = {'SENIOR': 'CBE', 'JUNIOR': 'CBE', 'PRIMARY': 'CBE', 'PP': 'CBE', 'OTHER': 'KCSE'}  # CBC for PP1 – Grade 12; KCSE for Forms 1–4


def q2(v):
    return Decimal(v).quantize(Q2, rounding=ROUND_HALF_UP) if v is not None else None


def ensure_default_schemes(school):
    for key in ('CBE', 'KCSE'):
        if not GradingScheme.all_objects.filter(school=school, preset=key).exists():
            GradingScheme.from_preset(school, key)


def settings_for(school):
    obj, _ = AnalyticsSettings.all_objects.get_or_create(school=school)
    return obj


class Grader:
    """Grade and points lookups for one class level, honouring subject-specific schemes."""

    def __init__(self, school, class_level):
        ensure_default_schemes(school)
        schemes = list(GradingScheme.all_objects.filter(school=school).prefetch_related('bands', 'class_levels', 'subjects'))
        for_level = [s for s in schemes if any(cl.pk == class_level.pk for cl in s.class_levels.all())]
        general = [s for s in for_level if not s.subjects.all()]
        default_key = LEVEL_DEFAULT.get(class_level.level_type, 'KCSE')
        self.scheme = general[0] if general else next((s for s in schemes if s.preset == default_key and not s.subjects.all()), schemes[0])
        self.subject_scheme = {}
        for s in schemes:
            subj = list(s.subjects.all())
            if subj and (not s.class_levels.all() or s in for_level):
                for sub in subj:
                    self.subject_scheme[sub.pk] = s
        self._bands = {s.pk: sorted(s.bands.all(), key=lambda b: -b.minimum) for s in schemes}

    def bands(self, scheme=None):
        return self._bands[(scheme or self.scheme).pk]

    def grade(self, pct, subject_id=None):
        scheme = self.subject_scheme.get(subject_id, self.scheme)
        for b in self._bands[scheme.pk]:
            if pct >= b.minimum:
                return b.grade, b.points
        last = self._bands[scheme.pk][-1]
        return last.grade, last.points

    def grade_for_points(self, points, subject_id=None):
        """Mean grade: round mean points half-up to the nearest band's points."""
        if points is None:
            return ''
        scheme = self.subject_scheme.get(subject_id, self.scheme)
        target = Decimal(points).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
        bands = self._bands[scheme.pk]
        best = min(bands, key=lambda b: abs(b.points - target))
        return best.grade

    @property
    def grade_order(self):
        return [b.grade for b in self.bands()]

    @property
    def max_points(self):
        return max((b.points for b in self.bands()), default=Decimal('12'))


def previous_exam(exam):
    """The exam sat by the same class just before this one."""
    seq = sorted(Examination.objects.filter(class_level=exam.class_level).select_related('term'),
                 key=lambda e: (e.date or e.term.start_date, e.pk))
    idx = next((i for i, e in enumerate(seq) if e.pk == exam.pk), None)
    return seq[idx - 1] if idx else None


def _rank(rows, key, field):
    """Standard competition ranking (1, 2, 2, 4)."""
    ordered = sorted(rows, key=key, reverse=True)
    last, pos = None, 0
    for i, r in enumerate(ordered, 1):
        k = key(r)
        if k != last:
            pos, last = i, k
        r[field] = pos
    return ordered


def _signature(exam):
    agg = Mark.objects.filter(examination=exam).aggregate(n=Count('id'), u=Max('updated_at'))
    return f"{agg['n']}:{agg['u'].timestamp() if agg['u'] else 0}"


def official_compare(exam):
    """The comparison chosen by an analysis admin, otherwise the exam sat just before."""
    from .models import ExamAnalysisConfig
    cfg = ExamAnalysisConfig.objects.filter(exam=exam).select_related('compare_with').first()
    if cfg:
        if cfg.no_comparison:
            return None
        if cfg.compare_with_id:
            return cfg.compare_with
    return previous_exam(exam)


def compute_exam(exam, compare='auto', use_cache=True):
    if compare == 'auto':
        compare = official_compare(exam)
    key = f"analytics:{exam.school_id}:{exam.pk}:{_signature(exam)}:{compare.pk if compare else 0}:{_signature(compare) if compare else ''}:{_settings_sig(exam.school_id)}"
    if use_cache:
        hit = cache.get(key)
        if hit is not None:
            return hit
    result = _compute(exam, compare)
    if use_cache:
        cache.set(key, result, 600)
    return result


def _settings_sig(school_id):
    from django.db.models import Max as _Max
    from .models import GradeBandDef
    s = AnalyticsSettings.all_objects.filter(school_id=school_id).values_list('updated_at', flat=True).first()
    b = GradeBandDef.all_objects.filter(school_id=school_id).aggregate(u=_Max('updated_at'))['u']
    g = GradingScheme.all_objects.filter(school_id=school_id).aggregate(u=_Max('updated_at'))['u']
    from .models import ClassPaperRule
    p = ClassPaperRule.all_objects.filter(school_id=school_id).aggregate(u=_Max('updated_at'))['u']
    return f"{s.timestamp() if s else 0}:{b.timestamp() if b else 0}:{g.timestamp() if g else 0}:{p.timestamp() if p else 0}"


def paper_params(exam, cfg):
    """Papers to be sat, compulsory papers and the ranking minimum: the class rule if set, otherwise the school setting."""
    from .models import ClassPaperRule
    rule = ClassPaperRule.objects.filter(class_level=exam.class_level).prefetch_related('compulsory_subjects').first()
    if rule:
        comp = {s.pk for s in rule.compulsory_subjects.all()} or (set(cfg.compulsory_subjects.values_list('pk', flat=True)) if cfg.pk else set())
        return {'papers': rule.papers_to_sit, 'min': rule.min_papers_ranked, 'compulsory': comp, 'rule': rule}
    return {'papers': cfg.best_n_subjects, 'min': cfg.min_subjects_ranked,
            'compulsory': set(cfg.compulsory_subjects.values_list('pk', flat=True)) if cfg.pk else set(), 'rule': None}


def _student_rows(exam, grader, cfg):
    maximum = Decimal(exam.maximum_marks)
    pp = paper_params(exam, cfg)
    compulsory = pp['compulsory']
    marks = Mark.objects.filter(examination=exam).select_related('student__stream', 'subject', 'teacher')
    by_student = OrderedDict()
    subjects = {}
    for m in marks:
        subjects[m.subject_id] = m.subject
        row = by_student.setdefault(m.student_id, {'student': m.student, 'stream': m.student.stream, 'gender': m.student.gender, 'marks': {}, 'special': {}})
        if m.status in ('X', 'Y'):
            row['special'][m.subject_id] = m.status  # absent / irregularity: shown, never counted
            continue
        pct = (m.score * 100 / maximum)
        grade, points = grader.grade(pct, m.subject_id)
        row['marks'][m.subject_id] = {'score': m.score, 'pct': pct, 'grade': grade, 'points': points, 'teacher': m.teacher, 'counted': True}
    best_n = pp['papers']
    for r in by_student.values():
        entries = r['marks']
        r['n'] = len(entries)
        if best_n and r['n'] > best_n:
            chosen = [sid for sid in entries if sid in compulsory][:best_n]
            rest = sorted((sid for sid in entries if sid not in chosen), key=lambda s: (-entries[s]['points'], -entries[s]['pct']))
            chosen += rest[:best_n - len(chosen)]
            for sid, e in entries.items():
                e['counted'] = sid in chosen
        counted = [e for e in entries.values() if e['counted']]
        r['n_counted'] = len(counted)
        r['total'] = sum((e['score'] for e in counted), D0)
        r['total_all'] = sum((e['score'] for e in entries.values()), D0)
        r['total_points'] = sum((e['points'] for e in counted), D0)
        r['mean_points'] = (r['total_points'] / len(counted)).quantize(Q3) if counted else None
        r['mean_pct'] = q2(sum((e['pct'] for e in counted), D0) / len(counted)) if counted else None
        r['mean_grade'] = grader.grade_for_points(r['mean_points'])
        r['ranked'] = r['n'] >= pp['min'] and r['n'] > 0
        r['incomplete'] = bool(best_n) and r['n'] < best_n
    exam._paper_params = pp
    return list(by_student.values()), subjects


def _rank_key(cfg):
    if cfg.ranking_basis == 'MARKS':
        return lambda r: (r['total'], r['mean_points'] or D0)
    if cfg.ranking_basis == 'PERCENT':
        return lambda r: (r['mean_pct'] or D0, r['mean_points'] or D0)
    return lambda r: (r['mean_points'] or D0, r['total'])


def _mean(values):
    values = [v for v in values if v is not None]
    return (sum(values, D0) / len(values)) if values else None


def _std(values):
    vals = [float(v) for v in values if v is not None]
    return round(statistics.pstdev(vals), 2) if len(vals) > 1 else 0.0


def _core(exam):
    """Rows + rankings only (used for the comparison exam)."""
    grader = Grader(exam.school, exam.class_level)
    cfg = settings_for(exam.school)
    rows, subjects = _student_rows(exam, grader, cfg)
    ranked = [r for r in rows if r['ranked'] and r['mean_points'] is not None]
    _rank(ranked, _rank_key(cfg), 'position')
    by_stream = defaultdict(list)
    for r in ranked:
        by_stream[r['stream'].pk if r['stream'] else 0].append(r)
    for srows in by_stream.values():
        _rank(srows, _rank_key(cfg), 'stream_position')
        for r in srows:
            r['stream_size'] = len(srows)
    for r in rows:
        r.setdefault('position', None)
        r.setdefault('stream_position', None)
        r.setdefault('stream_size', None)
    return grader, cfg, rows, subjects


def _compute(exam, compare):
    grader, cfg, rows, subjects = _core(exam)
    size = sum(1 for r in rows if r['position'])
    prev = None
    if compare:
        p_grader, p_cfg, p_rows, p_subjects = _core(compare)
        prev = {'exam': compare, 'rows': {r['student'].pk: r for r in p_rows}}
        prev['mean_points'] = _mean([r['mean_points'] for r in p_rows])
        prev['subject_points'] = {}
        prev['stream_points'] = {}
        for sid in p_subjects:
            prev['subject_points'][sid] = _mean([r['marks'][sid]['points'] for r in p_rows if sid in r['marks']])
        streams_prev = defaultdict(list)
        for r in p_rows:
            streams_prev[r['stream'].pk if r['stream'] else 0].append(r['mean_points'])
        prev['stream_points'] = {k: _mean(v) for k, v in streams_prev.items()}
        prev['teacher_points'] = defaultdict(list)
        for r in p_rows:
            for sid, e in r['marks'].items():
                prev['teacher_points'][(sid, r['stream'].pk if r['stream'] else 0)].append(e['points'])
    for r in rows:
        r['prev'] = None
        if prev and r['student'].pk in prev['rows']:
            pr = prev['rows'][r['student'].pk]
            dev = (r['mean_points'] - pr['mean_points']) if (r['mean_points'] is not None and pr['mean_points'] is not None) else None
            change = (pr['position'] - r['position']) if (pr['position'] and r['position']) else None
            r['prev'] = {'mean_points': pr['mean_points'], 'mean_grade': pr['mean_grade'], 'position': pr['position'], 'deviation': dev, 'pos_change': change}
    merit = sorted(rows, key=lambda r: (r['position'] is None, r['position'] or 0, r['student'].last_name))
    subj_order = sorted(subjects.values(), key=lambda s: (s.code or 'zzz', s.name))
    grade_order = grader.grade_order

    # ---- overall
    mean_points = _mean([r['mean_points'] for r in rows])
    overall = {
        'entries': len(rows), 'ranked': size, 'mean_points': q2(mean_points) if mean_points is not None else None,
        'mean_grade': grader.grade_for_points(mean_points), 'mean_pct': q2(_mean([r['mean_pct'] for r in rows])),
        'mean_total': q2(_mean([r['total'] for r in rows])), 'max_points': grader.max_points,
        'deviation': q2(mean_points - prev['mean_points']) if prev and mean_points is not None and prev['mean_points'] is not None else None,
        'prev_mean_points': q2(prev['mean_points']) if prev and prev['mean_points'] is not None else None,
        'top': merit[0] if merit and merit[0]['position'] else None,
    }
    dist = Counter(r['mean_grade'] for r in rows if r['mean_grade'])
    overall['grade_dist'] = [{'grade': g, 'count': dist.get(g, 0), 'pct': round(dist.get(g, 0) * 100 / len(rows), 1) if rows else 0} for g in grade_order]

    # ---- subjects
    targets = {(t.subject_id): t.target_points for t in PerformanceTarget.objects.filter(class_level=exam.class_level)}
    allocations = {(a.stream_id, a.subject_id): a.teacher for a in SubjectAllocation.objects.filter(stream__class_level=exam.class_level).select_related('teacher')}
    streams = sorted({r['stream'] for r in rows if r['stream']}, key=lambda s: s.name)
    subject_stats = []
    for s in subj_order:
        entries = [(r, r['marks'][s.pk]) for r in rows if s.pk in r['marks']]
        pts = [e['points'] for _, e in entries]
        pcts = [e['pct'] for _, e in entries]
        mp = _mean(pts)
        counts = Counter(e['grade'] for _, e in entries)
        bands = [b.grade for b in grader.bands(grader.subject_scheme.get(s.pk))]
        per_stream = OrderedDict()
        for st in streams:
            sp = [e['points'] for r, e in entries if r['stream'] and r['stream'].pk == st.pk]
            per_stream[st.pk] = q2(_mean(sp)) if sp else None
        gender = {g: q2(_mean([e['points'] for r, e in entries if r['gender'] == g])) for g in ('F', 'M')}
        gender['gap'] = q2(gender['F'] - gender['M']) if gender['F'] is not None and gender['M'] is not None else None
        top = sorted(entries, key=lambda x: -x[1]['score'])[:3]
        teachers = Counter()
        for r, e in entries:
            t = allocations.get((r['stream'].pk if r['stream'] else None, s.pk)) or e['teacher']
            if t:
                teachers[t.full_name] += 1
        prev_mp = prev['subject_points'].get(s.pk) if prev else None
        subject_stats.append({
            'subject': s, 'entries': len(entries), 'mean_score': q2(_mean([e['score'] for _, e in entries])), 'mean_pct': q2(_mean(pcts)),
            'mean_points': q2(mp), 'mean_grade': grader.grade_for_points(mp, s.pk), 'grades': [(g, counts.get(g, 0)) for g in bands],
            'highest': max((e['score'] for _, e in entries), default=None), 'lowest': min((e['score'] for _, e in entries), default=None),
            'std': _std(pcts), 'per_stream': per_stream, 'gender': gender, 'top': top, 'teachers': [t for t, _ in teachers.most_common(3)],
            'prev_mean_points': q2(prev_mp) if prev_mp is not None else None,
            'deviation': q2(mp - prev_mp) if mp is not None and prev_mp is not None else None,
            'target': targets.get(s.pk), 'vs_target': q2(mp - targets[s.pk]) if mp is not None and s.pk in targets else None,
            'pass_rate': round(sum(1 for p in pcts if p >= 50) * 100 / len(pcts), 1) if pcts else None,
            'absent': sum(1 for r in rows if r['special'].get(s.pk) == 'X'), 'irregular': sum(1 for r in rows if r['special'].get(s.pk) == 'Y'),
        })
    _rank(subject_stats, lambda x: x['mean_points'] or D0, 'rank')

    # ---- streams
    stream_stats = []
    for st in streams + ([None] if any(r['stream'] is None for r in rows) else []):
        srows = [r for r in rows if (r['stream'] and st and r['stream'].pk == st.pk) or (st is None and r['stream'] is None)]
        mp = _mean([r['mean_points'] for r in srows])
        c = Counter(r['mean_grade'] for r in srows)
        prev_mp = prev['stream_points'].get(st.pk if st else 0) if prev else None
        best = min((r for r in srows if r['stream_position']), key=lambda r: r['stream_position'], default=None)
        stream_stats.append({'stream': st, 'name': st.name if st else 'No stream', 'entries': len(srows), 'mean_points': q2(mp),
                             'mean_grade': grader.grade_for_points(mp), 'mean_pct': q2(_mean([r['mean_pct'] for r in srows])),
                             'grades': [(g, c.get(g, 0)) for g in grade_order], 'top': best,
                             'deviation': q2(mp - prev_mp) if mp is not None and prev_mp is not None else None,
                             'class_teacher': _class_teacher(st)})
    stream_stats = _rank(stream_stats, lambda x: x['mean_points'] or D0, 'rank')

    # ---- teachers (subject × stream)
    groups = defaultdict(list)
    for r in rows:
        for sid, e in r['marks'].items():
            t = allocations.get((r['stream'].pk if r['stream'] else None, sid)) or e['teacher']
            groups[(t.pk if t else 0, t.full_name if t else 'Not assigned', sid, r['stream'].pk if r['stream'] else 0, r['stream'].name if r['stream'] else '—')].append(e['points'])
    teacher_stats = []
    for (tid, tname, sid, stid, stname), pts in groups.items():
        mp = _mean(pts)
        pp = _mean(prev['teacher_points'].get((sid, stid), [])) if prev else None
        teacher_stats.append({'teacher': tname, 'teacher_id': tid, 'subject': subjects[sid], 'stream': stname, 'entries': len(pts), 'mean_points': q2(mp),
                              'mean_grade': grader.grade_for_points(mp, sid), 'deviation': q2(mp - pp) if pp is not None else None})
    _rank(teacher_stats, lambda x: x['mean_points'] or D0, 'rank')
    teacher_summary = defaultdict(list)
    for t in teacher_stats:
        teacher_summary[t['teacher']].append(t)
    teacher_overall = sorted(({'teacher': name, 'classes': len(v), 'entries': sum(x['entries'] for x in v),
                               'mean_points': q2(_mean([x['mean_points'] for x in v for _ in range(x['entries'])])),
                               'subjects': sorted({x['subject'].name for x in v})} for name, v in teacher_summary.items()),
                             key=lambda x: -(x['mean_points'] or 0))

    # ---- gender
    gender = {}
    for g, label in (('F', 'Girls'), ('M', 'Boys')):
        grows = [r for r in rows if r['gender'] == g]
        mp = _mean([r['mean_points'] for r in grows])
        gender[g] = {'label': label, 'entries': len(grows), 'mean_points': q2(mp), 'mean_grade': grader.grade_for_points(mp),
                     'top': min((r for r in grows if r['position']), key=lambda r: r['position'], default=None)}

    # ---- improvement
    with_dev = [r for r in rows if r['prev'] and r['prev']['deviation'] is not None]
    improved = sorted(with_dev, key=lambda r: -r['prev']['deviation'])[:10]
    dropped = sorted(with_dev, key=lambda r: r['prev']['deviation'])[:10]
    dropped = [r for r in dropped if r['prev']['deviation'] < 0]
    improved = [r for r in improved if r['prev']['deviation'] > 0]
    movement = {'improved': sum(1 for r in with_dev if r['prev']['deviation'] > 0), 'dropped': sum(1 for r in with_dev if r['prev']['deviation'] < 0),
                'same': sum(1 for r in with_dev if r['prev']['deviation'] == 0), 'compared': len(with_dev)}

    # ---- top per subject and per stream
    top_streams = OrderedDict((st['name'], [r for r in merit if r['stream_position'] and ((r['stream'] and st['stream'] and r['stream'].pk == st['stream'].pk))][:5]) for st in stream_stats if st['stream'])
    target = PerformanceTarget.objects.filter(class_level=exam.class_level, subject__isnull=True).values_list('target_points', flat=True).first()
    overall['target'] = target
    overall['vs_target'] = q2(mean_points - target) if target is not None and mean_points is not None else None
    return {
        'exam': exam, 'compare': compare, 'grader': grader, 'settings': cfg, 'rows': merit, 'subjects': subj_order, 'streams': streams,
        'overall': overall, 'subject_stats': subject_stats, 'stream_stats': stream_stats, 'teacher_stats': sorted(teacher_stats, key=lambda x: x['rank']),
        'teacher_overall': teacher_overall, 'gender': gender, 'improved': improved, 'dropped': dropped, 'movement': movement,
        'top_streams': top_streams, 'grade_order': grade_order, 'size': size,
        'papers': {'to_sit': getattr(exam, '_paper_params', {}).get('papers'), 'min': getattr(exam, '_paper_params', {}).get('min'),
                   'from_class': bool(getattr(exam, '_paper_params', {}).get('rule')),
                   'compulsory': [subjects[sid].name for sid in getattr(exam, '_paper_params', {}).get('compulsory', set()) if sid in subjects],
                   'incomplete': [r for r in rows if r.get('incomplete')]},
    }


def _class_teacher(stream):
    if not stream:
        return ''
    try:
        from academics.models import ClassTeacher
        ct = ClassTeacher.objects.filter(stream=stream).select_related('teacher').first()
        return ct.teacher.full_name if ct else ''
    except Exception:
        return ''


# ------------------------------------------------------------------ trends
def exams_for_level(class_level, year=None):
    qs = Examination.objects.filter(class_level=class_level).select_related('term', 'academic_year')
    if year:
        qs = qs.filter(academic_year=year)
    return sorted(qs, key=lambda e: (e.date or e.term.start_date, e.pk))


def class_trend(exams):
    """Mean points per exam overall, per subject and per stream."""
    points = []
    subject_series = OrderedDict()
    stream_series = OrderedDict()
    for ex in exams:
        a = compute_exam(ex, compare=None)
        points.append({'exam': ex, 'mean_points': a['overall']['mean_points'], 'mean_grade': a['overall']['mean_grade'], 'entries': a['overall']['entries']})
        for s in a['subject_stats']:
            subject_series.setdefault(s['subject'].name, {})[ex.pk] = s['mean_points']
        for st in a['stream_stats']:
            stream_series.setdefault(st['name'], {})[ex.pk] = st['mean_points']
    return {'exams': exams, 'overall': points, 'subjects': subject_series, 'streams': stream_series}


def student_history(student):
    """Every exam the learner sat with mean, grade, positions and subject results."""
    exam_ids = Mark.objects.filter(student=student).values_list('examination_id', flat=True).distinct()
    exams = sorted(Examination.objects.filter(pk__in=exam_ids).select_related('term', 'class_level', 'academic_year'),
                   key=lambda e: (e.date or e.term.start_date, e.pk))
    history = []
    subject_series = OrderedDict()
    for ex in exams:
        a = compute_exam(ex)
        row = next((r for r in a['rows'] if r['student'].pk == student.pk), None)
        if not row:
            continue
        history.append({'exam': ex, 'row': row, 'size': a['size'], 'class_mean': a['overall']['mean_points'],
                        'stream_size': row['stream_size']})
        for sid, e in row['marks'].items():
            name = next((s.name for s in a['subjects'] if s.pk == sid), str(sid))
            subject_series.setdefault(name, {})[ex.pk] = {'pct': q2(e['pct']), 'grade': e['grade'], 'points': e['points']}
    return {'history': history, 'subjects': subject_series, 'exams': [h['exam'] for h in history]}
