"""Exam analytics pages: dashboard, exam analysis, merit lists, trends, learner history, result slips, settings, family view."""
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.db import transaction
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.safestring import mark_safe

from academics.forms import StyledModelForm
from school.access_control import permission_required, request_has_permission
from school.models import Examination, Student, ClassLevel, AcademicYear, Term, Subject, Stream, StaffMember, Guardian
from . import charts
from .engine import compute_exam, previous_exam, official_compare, exams_for_level, class_trend, student_history, settings_for, ensure_default_schemes, Grader
from .models import GradingScheme, GradeBandDef, AnalyticsSettings, SubjectAllocation, PerformanceTarget, PRESETS, SPECIAL_GRADES, ExamAnalysisConfig, ClassPaperRule

TABS = [('overview', 'Overview'), ('merit', 'Merit list'), ('subjects', 'Subjects'), ('streams', 'Streams'), ('teachers', 'Teachers'),
        ('gender', 'Gender'), ('movement', 'Improvement')]


def _exam_label(e):
    return f'{e.name} · {e.term.name} {e.academic_year.name}'


# ------------------------------------------------------------------ dashboard
@permission_required('analytics.view')
def home(request):
    years = AcademicYear.objects.order_by('-start_date')
    year = years.filter(pk=request.GET.get('year') or 0).first() or years.filter(is_current=True).first() or years.first()
    levels = ClassLevel.objects.order_by('name')
    cards = []
    for lvl in levels:
        exams = exams_for_level(lvl, year)
        if not exams:
            continue
        rows = []
        for ex in exams[-6:]:
            a = compute_exam(ex)
            rows.append({'exam': ex, 'o': a['overall'], 'top': a['overall']['top']})
        series = [('Mean points', [r['o']['mean_points'] for r in rows])]
        cards.append({'level': lvl, 'rows': list(reversed(rows)), 'latest': rows[-1],
                      'chart': mark_safe(charts.line_chart([r['exam'].name for r in rows], series, y_max=rows[-1]['o']['max_points'], height=170, width=520, show_values=True))})
    return render(request, 'analytics/home.html', {'years': years, 'year': year, 'cards': cards})


# ------------------------------------------------------------------ exam analysis
@permission_required('analytics.view')
def exam_analysis(request, pk):
    exam = get_object_or_404(Examination.objects.select_related('term', 'academic_year', 'class_level'), pk=pk)
    others = [e for e in Examination.objects.select_related('term', 'academic_year', 'class_level').order_by('-date', '-pk')[:80] if e.pk != exam.pk]
    can_manage = request_has_permission(request, 'analytics.manage')
    config = ExamAnalysisConfig.objects.filter(exam=exam).select_related('compare_with', 'set_by').first()
    if request.method == 'POST' and request.POST.get('action') == 'set_compare':
        if not can_manage:
            return HttpResponseForbidden('Only an exam analysis admin can choose the comparison exam.')
        choice = request.POST.get('compare', '')
        config = config or ExamAnalysisConfig(exam=exam)
        config.no_comparison = choice == 'none'
        config.compare_with = Examination.objects.filter(pk=int(choice)).exclude(pk=exam.pk).first() if choice.isdigit() else None
        config.set_by = request.user
        config.save()
        messages.success(request, 'Official comparison saved. Everyone, including result slips and families, now sees this comparison.')
        return redirect(f"{request.path}?tab={request.POST.get('tab', 'overview')}")
    cmp_param = request.GET.get('compare', '') if can_manage else ''
    if cmp_param == 'none':
        compare = None
    elif cmp_param.isdigit():
        compare = Examination.objects.filter(pk=int(cmp_param)).first()
    else:
        compare = official_compare(exam)
    official = official_compare(exam)
    a = compute_exam(exam, compare=compare)
    tab = request.GET.get('tab', 'overview')
    stream_id = request.GET.get('stream', '')
    rows = a['rows']
    if stream_id.isdigit():
        rows = [r for r in rows if r['stream'] and r['stream'].pk == int(stream_id)]
    export = request.GET.get('export')
    if export:
        from .exports import merit_xlsx, merit_pdf, analysis_pdf, analysis_xlsx, slips_pdf
        name = f"{exam.class_level.name}-{exam.name}".replace(' ', '_').replace('/', '-')
        if export == 'merit_xlsx':
            return _file(merit_xlsx(a, rows, request.current_school), f'{name}-merit-list.xlsx')
        if export == 'merit_pdf':
            return _file(merit_pdf(a, rows, request.current_school), f'{name}-merit-list.pdf')
        if export == 'report_pdf':
            return _file(analysis_pdf(a, request.current_school), f'{name}-analysis.pdf')
        if export == 'analysis_xlsx':
            return _file(analysis_xlsx(a, request.current_school), f'{name}-analysis.xlsx')
        if export == 'slips_pdf':
            return _file(slips_pdf(a, rows, request.current_school), f'{name}-result-slips.pdf')
        raise Http404
    gc = charts.grade_colors(a['grade_order'])
    ctx = {'a': a, 'exam': exam, 'tab': tab, 'tabs': TABS, 'rows': rows, 'others': others, 'compare': compare, 'cmp_param': cmp_param, 'stream_id': stream_id,
           'exam_label': _exam_label(exam), 'can_manage': can_manage, 'config': config, 'official': official,
           'is_preview': bool(cmp_param) and (compare != official)}
    if tab == 'overview':
        ctx['grade_chart'] = mark_safe(charts.bar_chart([(g['grade'], g['count']) for g in a['overall']['grade_dist']], value_fmt='{:.0f}', highlight=gc, height=210))
        ctx['subject_chart'] = mark_safe(charts.bar_chart([(s['subject'].name, s['mean_points']) for s in sorted(a['subject_stats'], key=lambda x: x['rank'])],
                                                          y_max=a['overall']['max_points'], height=230))
        ctx['stream_chart'] = mark_safe(charts.bar_chart([(s['name'], s['mean_points']) for s in a['stream_stats']], y_max=a['overall']['max_points'], color='#10b981', height=200))
    return render(request, 'analytics/exam.html', ctx)


def _file(data, filename):
    ctype = 'application/pdf' if filename.endswith('.pdf') else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    resp = HttpResponse(data, content_type=ctype)
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


# ------------------------------------------------------------------ learner
def _can_see_student(request, student):
    if request_has_permission(request, 'analytics.view'):
        return True
    guardian = Guardian.objects.filter(user=request.user).first()
    own = Student.objects.filter(user=request.user).first()
    return bool((guardian and guardian.students.filter(pk=student.pk).exists()) or (own and own.pk == student.pk))


@login_required
def student_view(request, sid):
    student = get_object_or_404(Student.objects.select_related('class_level', 'stream'), pk=sid)
    if not _can_see_student(request, student):
        return HttpResponseForbidden('You are not authorised to view this learner.')
    staff = request_has_permission(request, 'analytics.view')
    cfg = settings_for(request.current_school)
    h = student_history(student)
    labels = [e.name for e in h['exams']]
    max_pts = Grader(request.current_school, student.class_level).max_points
    mean_chart = mark_safe(charts.line_chart(labels, [('Mean points', [x['row']['mean_points'] for x in h['history']]),
                                                      ('Class mean', [x['class_mean'] for x in h['history']])], y_max=max_pts, show_values=True))
    subj_chart = mark_safe(charts.line_chart(labels, [(name, [v.get(e.pk, {}).get('pct') for e in h['exams']]) for name, v in h['subjects'].items()], y_max=100, height=300))
    pos_chart = None
    if staff or cfg.show_positions_to_families:
        pos_chart = mark_safe(charts.line_chart(labels, [('Position', [(-x['row']['position']) if x['row']['position'] else None for x in h['history']])], y_max=0,
                                                y_min=-max([x['size'] for x in h['history']] or [1]), height=180)) if h['history'] else None
    latest = h['history'][-1] if h['history'] else None
    strengths = []
    if latest:
        subs = sorted(latest['row']['marks'].items(), key=lambda kv: -kv[1]['pct'])
        strengths = subs
    subject_names = {}
    if latest:
        a = compute_exam(latest['exam'], compare=None)
        subject_names = {s.pk: s.name for s in a['subjects']}
    return render(request, 'analytics/student.html', {
        'student': student, 'h': h, 'mean_chart': mean_chart, 'subj_chart': subj_chart, 'pos_chart': pos_chart, 'latest': latest,
        'strengths': [(subject_names.get(sid, sid), e) for sid, e in strengths], 'staff': staff,
        'show_pos': staff or cfg.show_positions_to_families, 'base': 'school/base.html'})


@login_required
def slip(request, pk, sid):
    exam = get_object_or_404(Examination.objects.select_related('term', 'academic_year', 'class_level'), pk=pk)
    student = get_object_or_404(Student, pk=sid)
    if not _can_see_student(request, student):
        return HttpResponseForbidden('You are not authorised to view this learner.')
    a = compute_exam(exam)
    row = next((r for r in a['rows'] if r['student'].pk == student.pk), None)
    if not row:
        raise Http404
    from .exports import slips_pdf
    staff = request_has_permission(request, 'analytics.view')
    return _file(slips_pdf(a, [row], request.current_school, show_positions=staff or a['settings'].show_positions_to_families),
                 f'result-slip-{student.admission_number.replace("/", "-")}.pdf')


# ------------------------------------------------------------------ trends
@permission_required('analytics.view')
def trends(request):
    levels = ClassLevel.objects.order_by('name')
    level = levels.filter(pk=request.GET.get('level') or 0).first() or levels.first()
    years = AcademicYear.objects.order_by('-start_date')
    year_param = request.GET.get('year', '')
    year = years.filter(pk=year_param).first() if year_param.isdigit() else None
    if not level:
        return render(request, 'analytics/trends.html', {'levels': levels, 'years': years})
    exams = exams_for_level(level, year)
    t = class_trend(exams)
    labels = [e.name if year else f'{e.name} ({e.academic_year.name})' for e in exams]
    max_pts = Grader(request.current_school, level).max_points
    subjects_chosen = request.GET.getlist('subject')
    subj_series = [(n, [v.get(e.pk) for e in exams]) for n, v in t['subjects'].items() if not subjects_chosen or n in subjects_chosen]
    return render(request, 'analytics/trends.html', {
        'levels': levels, 'level': level, 'years': years, 'year': year, 't': t, 'labels': labels, 'subjects_chosen': subjects_chosen,
        'overall_chart': mark_safe(charts.line_chart(labels, [('Class mean points', [p['mean_points'] for p in t['overall']])], y_max=max_pts, show_values=True)),
        'subject_chart': mark_safe(charts.line_chart(labels, subj_series, y_max=max_pts, height=320)),
        'stream_chart': mark_safe(charts.line_chart(labels, [(n, [v.get(e.pk) for e in exams]) for n, v in t['streams'].items()], y_max=max_pts)),
        'subject_rows': [(n, [v.get(e.pk) for e in exams]) for n, v in t['subjects'].items()],
        'stream_rows': [(n, [v.get(e.pk) for e in exams]) for n, v in t['streams'].items()],
    })


# ------------------------------------------------------------------ settings
class SettingsForm(StyledModelForm):
    class Meta:
        model = AnalyticsSettings
        fields = ['ranking_basis', 'best_n_subjects', 'compulsory_subjects', 'min_subjects_ranked', 'show_positions_to_families', 'show_class_size']
        labels = {'best_n_subjects': 'Papers to be sat (school default)', 'compulsory_subjects': 'Compulsory papers (school default)',
                  'min_subjects_ranked': 'Minimum papers to be ranked (school default)'}
        help_texts = {'best_n_subjects': 'Used for classes without their own rule under “Papers per class”. 0 = count every paper taken.'}
        widgets = {'compulsory_subjects': forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['compulsory_subjects'].widget.attrs['class'] = 'form-check-input'


class SchemeForm(StyledModelForm):
    class Meta:
        model = GradingScheme
        fields = ['name', 'class_levels', 'subjects']
        widgets = {'class_levels': forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'}),
                   'subjects': forms.CheckboxSelectMultiple(attrs={'class': 'form-check-input'})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from school.cbc import sort_key
        for f in ('class_levels', 'subjects'):
            self.fields[f].widget.attrs['class'] = 'form-check-input'
        self.fields['class_levels'].queryset = ClassLevel.objects.all()
        self.fields['class_levels'].choices = sorted(self.fields['class_levels'].choices, key=lambda c: sort_key(str(c[1])))


@permission_required('analytics.view')
def settings_view(request):
    can_edit = request_has_permission(request, 'analytics.manage')
    school = request.current_school
    ensure_default_schemes(school)
    cfg = settings_for(school)
    tab = request.GET.get('tab', 'ranking')
    form = SettingsForm(request.POST or None, instance=cfg, prefix='s')
    can_appoint = request_has_permission(request, 'analytics.appoint')
    if request.method == 'POST' and request.POST.get('action') == 'admins':
        if not can_appoint:
            return HttpResponseForbidden('Only the principal (or school administrator) can appoint exam analysis admins.')
        from school.models import SchoolMembership
        for m in SchoolMembership.objects.filter(school=school, is_active=True):
            if m.user_id == request.user.id or m.user.is_superuser:
                continue
            if f'present_{m.pk}' not in request.POST:
                continue
            extra = set(m.extra_permissions or []) - {'analytics.view', 'analytics.manage'}
            level_ = request.POST.get(f'access_{m.pk}', '')
            if level_ == 'manage':
                extra |= {'analytics.view', 'analytics.manage'}
            elif level_ == 'view':
                extra |= {'analytics.view'}
            if sorted(extra) != sorted(m.extra_permissions or []):
                m.extra_permissions = sorted(extra)
                m.save(update_fields=['extra_permissions', 'updated_at'])
        messages.success(request, 'Exam analysis access saved.')
        return redirect(f'{request.path}?tab=admins')
    if request.method == 'POST':
        if not can_edit:
            return HttpResponseForbidden('You do not have permission to change analytics settings.')
        action = request.POST.get('action')
        if action == 'settings' and form.is_valid():
            form.save()
            messages.success(request, 'Ranking settings saved.')
            return redirect(f'{request.path}?tab=ranking')
        if action == 'scheme':
            scheme = GradingScheme.objects.filter(pk=request.POST.get('scheme')).first()
            sf = SchemeForm(request.POST, instance=scheme, prefix=f'g{scheme.pk if scheme else "new"}')
            if sf.is_valid():
                scheme = sf.save()
                for b in scheme.bands.all():
                    g, mn, pt = request.POST.get(f'grade_{b.pk}'), request.POST.get(f'min_{b.pk}'), request.POST.get(f'pts_{b.pk}')
                    if request.POST.get(f'del_{b.pk}'):
                        b.delete()
                        continue
                    if g is not None:
                        try:
                            b.grade, b.minimum, b.points = g.strip()[:6], Decimal(mn), Decimal(pt)
                            b.remark = (request.POST.get(f'rem_{b.pk}') or '')[:60]
                            b.save()
                        except Exception:
                            messages.error(request, f'Check the band {g}.')
                if request.POST.get('new_grade'):
                    try:
                        GradeBandDef.objects.create(scheme=scheme, grade=request.POST['new_grade'][:6], minimum=Decimal(request.POST.get('new_min') or 0),
                                                    points=Decimal(request.POST.get('new_pts') or 0), remark=request.POST.get('new_rem', '')[:60])
                    except Exception:
                        messages.error(request, 'Check the new band.')
                messages.success(request, f'{scheme.name} saved.')
            else:
                messages.error(request, 'Check the grading scheme.')
            return redirect(f'{request.path}?tab=grading')
        if action == 'preset' and request.POST.get('preset') in PRESETS:
            s = GradingScheme.from_preset(school, request.POST['preset'])
            s.name = f'{s.name} (copy)'
            s.save()
            messages.success(request, 'Scheme added. Assign it to classes or subjects below.')
            return redirect(f'{request.path}?tab=grading')
        if action == 'delete_scheme':
            s = get_object_or_404(GradingScheme, pk=request.POST.get('scheme'))
            if s.preset and GradingScheme.objects.filter(preset=s.preset).count() == 1:
                messages.error(request, 'Keep at least one default scheme of each type.')
            else:
                s.delete()
                messages.success(request, 'Scheme deleted.')
            return redirect(f'{request.path}?tab=grading')
        if action == 'allocation':
            stream = get_object_or_404(Stream, pk=request.POST.get('stream'))
            problems = []
            with transaction.atomic():
                for subj in Subject.objects.all():
                    tid = request.POST.get(f'teacher_{subj.pk}')
                    if tid is None:
                        continue
                    co_ids = [x for x in (request.POST.get(f'co1_{subj.pk}', ''), request.POST.get(f'co2_{subj.pk}', '')) if x]
                    if not tid:
                        if co_ids:
                            problems.append(f'{subj.name}: choose the main teacher before adding co-teachers.')
                            continue
                        SubjectAllocation.objects.filter(stream=stream, subject=subj).delete()
                        continue
                    ids = [tid] + co_ids
                    if len(set(ids)) != len(ids):
                        problems.append(f'{subj.name}: the same teacher is selected more than once.')
                        continue
                    if len(ids) > SubjectAllocation.MAX_TEACHERS:
                        problems.append(f'{subj.name}: at most {SubjectAllocation.MAX_TEACHERS} teachers.')
                        continue
                    a, _ = SubjectAllocation.objects.update_or_create(stream=stream, subject=subj, defaults={'teacher': get_object_or_404(StaffMember, pk=tid)})
                    a.co_teachers.set(StaffMember.objects.filter(pk__in=co_ids))
            for p_ in problems:
                messages.error(request, p_)
            messages.success(request, f'Subject teachers saved for {stream}.' + (' Some rows were not changed — see the errors.' if problems else ''))
            return redirect(f'{request.path}?tab=teachers&stream={stream.pk}')
        if action == 'papers':
            level = get_object_or_404(ClassLevel, pk=request.POST.get('level'))
            try:
                n = int(request.POST.get('papers_to_sit') or 0)
                mn = int(request.POST.get('min_papers_ranked') or 1)
            except ValueError:
                n, mn = -1, 1
            if request.POST.get('clear'):
                ClassPaperRule.objects.filter(class_level=level).delete()
                messages.success(request, f'{level}: back to the school-wide setting.')
            elif n < 1 or n > 30 or mn < 1 or mn > n:
                messages.error(request, 'Papers to be sat must be 1–30, and the ranking minimum between 1 and that number.')
            else:
                rule, _ = ClassPaperRule.objects.get_or_create(class_level=level, defaults={'papers_to_sit': n})
                rule.papers_to_sit, rule.min_papers_ranked, rule.set_by = n, mn, request.user
                rule.save()
                rule.compulsory_subjects.set(Subject.objects.filter(pk__in=request.POST.getlist('compulsory')))
                rule.save()
                messages.success(request, f'{level}: learners sit {n} papers' + (f' ({rule.compulsory_subjects.count()} compulsory).' if rule.compulsory_subjects.exists() else '.'))
            return redirect(f'{request.path}?tab=papers&level={level.pk}')
        if action == 'targets':
            level = get_object_or_404(ClassLevel, pk=request.POST.get('level'))
            for key, val in request.POST.items():
                if not key.startswith('target_'):
                    continue
                sid = key[7:]
                subj = Subject.objects.filter(pk=sid).first() if sid != 'all' else None
                if sid != 'all' and not subj:
                    continue
                qs = PerformanceTarget.objects.filter(class_level=level, subject=subj)
                if val.strip():
                    try:
                        v = Decimal(val)
                    except Exception:
                        continue
                    if qs.exists():
                        qs.update(target_points=v)
                    else:
                        PerformanceTarget.objects.create(class_level=level, subject=subj, target_points=v)
                else:
                    qs.delete()
            messages.success(request, f'Targets saved for {level}.')
            return redirect(f'{request.path}?tab=targets&level={level.pk}')
    schemes = []
    for sc in GradingScheme.objects.prefetch_related('bands', 'class_levels', 'subjects'):
        bands = sorted(sc.bands.all(), key=lambda b: -b.minimum)
        for i, b in enumerate(bands):
            b.high = Decimal('100') if i == 0 else bands[i - 1].minimum - 1
        schemes.append((sc, SchemeForm(instance=sc, prefix=f'g{sc.pk}'), bands))
    streams = Stream.objects.select_related('class_level').order_by('class_level__name', 'name')
    stream = streams.filter(pk=request.GET.get('stream') or 0).first() or streams.first()
    alloc_objs = {a.subject_id: a for a in SubjectAllocation.objects.filter(stream=stream).prefetch_related('co_teachers')} if stream else {}
    stream_subjects = list(Subject.objects.filter(class_level=stream.class_level).distinct().order_by('name')) if stream else []
    if stream and not stream_subjects:
        stream_subjects = list(Subject.objects.order_by('name'))
    levels = ClassLevel.objects.order_by('name')
    level = levels.filter(pk=request.GET.get('level') or 0).first() or levels.first()
    targets = {(t.subject_id or 'all'): t.target_points for t in PerformanceTarget.objects.filter(class_level=level)} if level else {}
    from school.cbc import sort_key
    paper_rows = []
    rules = {r.class_level_id: r for r in ClassPaperRule.objects.prefetch_related('compulsory_subjects')}
    for lv in sorted(levels, key=lambda l: sort_key(l.name)):
        paper_rows.append({'level': lv, 'rule': rules.get(lv.pk), 'subjects': Subject.objects.filter(class_level=lv).distinct().order_by('code', 'name')})
    paper_level = next((r for r in paper_rows if str(r['level'].pk) == request.GET.get('level', '')), paper_rows[0] if paper_rows else None)
    admin_rows = []
    if can_appoint:
        from school.models import SchoolMembership
        from school.access_control import permissions_for_membership
        for m in SchoolMembership.objects.filter(school=school, is_active=True).select_related('user').prefetch_related('roles').order_by('user__first_name', 'user__username'):
            role_perms = set()
            for r in m.roles.all():
                role_perms |= set(r.permissions or [])
            if {r.code for r in m.roles.all()} & {'student', 'guardian'}:
                continue
            extra = set(m.extra_permissions or [])
            via_role = 'manage' if 'analytics.manage' in role_perms else 'view' if 'analytics.view' in role_perms else ''
            chosen = 'manage' if 'analytics.manage' in extra else 'view' if 'analytics.view' in extra else ''
            admin_rows.append({'m': m, 'roles': ', '.join(r.name for r in m.roles.all()), 'via_role': via_role, 'chosen': chosen, 'is_me': m.user_id == request.user.id})
    level_subjects = list(Subject.objects.filter(class_level=level).distinct().order_by('name')) if level else []
    return render(request, 'analytics/settings.html', {
        'tab': tab, 'form': form, 'schemes': schemes, 'can_edit': can_edit, 'streams': streams, 'stream': stream,
        'subject_rows': [(s, alloc_objs[s.pk].teacher_id if s.pk in alloc_objs else None,
                          ([t.pk for t in alloc_objs[s.pk].co_teachers.all()] + [None, None])[:2] if s.pk in alloc_objs else [None, None]) for s in stream_subjects], 'staff': StaffMember.objects.filter(active=True).order_by('full_name'),
        'levels': levels, 'level': level, 'target_rows': [(s, targets.get(s.pk)) for s in level_subjects], 'target_all': targets.get('all'),
        'presets': [(k, v[0]) for k, v in PRESETS.items()], 'special_grades': SPECIAL_GRADES,
        'paper_rows': paper_rows, 'paper_level': paper_level, 'can_appoint': can_appoint, 'admin_rows': admin_rows, 'cfg': cfg})


# ------------------------------------------------------------------ family portal
@login_required
def portal_performance(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    own = Student.objects.filter(user=request.user).first()
    students = list(guardian.students.filter(status='ACTIVE')) if guardian else ([own] if own else [])
    if len(students) == 1:
        return redirect('analytics_student', sid=students[0].pk)
    if not students:
        return redirect('portal_home')
    return render(request, 'analytics/portal_pick.html', {'students': students})


# ------------------------------------------------------------------ exam planner (three terms × opener / mid-term / end-term)
PLAN_SERIES = [('OPENER', 'Opener'), ('MIDTERM', 'Mid-term'), ('ENDTERM', 'End-term')]


def _default_date(term, series):
    from datetime import timedelta
    span = (term.end_date - term.start_date).days
    return {'OPENER': term.start_date + timedelta(days=min(7, span)), 'MIDTERM': term.start_date + timedelta(days=span // 2),
            'ENDTERM': term.end_date - timedelta(days=min(10, span))}[series]


@permission_required('analytics.manage')
def planner(request):
    from datetime import date as _date
    from django.db import transaction
    from django.utils.dateparse import parse_date
    years = AcademicYear.objects.order_by('-start_date')
    year = years.filter(pk=request.GET.get('year') or request.POST.get('year') or 0).first() or years.filter(is_current=True).first() or years.first()
    action = request.POST.get('action')
    profile = getattr(request, 'current_school', None)
    n_sem = (profile.tertiary_semesters if profile and profile.offers_tertiary else 0)
    has_terms = not profile or not profile.offers_tertiary or any((profile.offers_early, profile.offers_primary, profile.offers_junior, profile.offers_senior))
    if request.method == 'POST' and action == 'new_year':
        name = (request.POST.get('name') or '').strip()
        term_dates = [parse_date(request.POST.get(k) or '') for k in ('t1s', 't1e', 't2s', 't2e', 't3s', 't3e')] if has_terms else []
        sem_dates = [parse_date(request.POST.get(f's{i}{k}') or '') for i in range(1, n_sem + 1) for k in ('s', 'e')] if n_sem else []
        everything = term_dates + sem_dates
        if not name or not everything or not all(everything):
            messages.error(request, 'Give the year a name and the start and end date of every ' + ('term' if has_terms and not n_sem else 'semester' if n_sem and not has_terms else 'term and semester') + '.')
        elif any(term_dates[i] >= term_dates[i + 1] for i in range(len(term_dates) - 1)):
            messages.error(request, 'Term dates must follow each other: Term 1, then Term 2, then Term 3.')
        elif any(sem_dates[i] >= sem_dates[i + 1] for i in range(len(sem_dates) - 1)):
            messages.error(request, 'Semester dates must follow each other: Semester 1, then Semester 2' + (', then Semester 3.' if n_sem == 3 else '.'))
        elif AcademicYear.objects.filter(name__iexact=name).exists():
            messages.error(request, f'An academic year called {name} already exists.')
        else:
            with transaction.atomic():
                current = bool(request.POST.get('current'))
                if current:
                    AcademicYear.objects.update(is_current=False)
                y = AcademicYear.objects.create(name=name, start_date=min(everything), end_date=max(everything), is_current=current)
                for i in range(len(term_dates) // 2):
                    Term.objects.create(academic_year=y, name=f'Term {i + 1}', start_date=term_dates[i * 2], end_date=term_dates[i * 2 + 1])
                for i in range(n_sem):
                    Term.objects.create(academic_year=y, name=f'Semester {i + 1}', start_date=sem_dates[i * 2], end_date=sem_dates[i * 2 + 1])
            made = ([ 'Term 1, Term 2 and Term 3'] if term_dates else []) + ([', '.join(f'Semester {i + 1}' for i in range(n_sem))] if n_sem else [])
            messages.success(request, f'{name} created with ' + ' and '.join(made) + '.')
            return redirect(f'{request.path}?year={y.pk}')
    if request.method == 'POST' and action == 'add_semester' and year and n_sem:
        n = Term.objects.filter(academic_year=year, name__startswith='Semester').count() + 1
        s_, e_ = parse_date(request.POST.get('start') or ''), parse_date(request.POST.get('end') or '')
        if n > n_sem:
            messages.error(request, f'This year already has {n_sem} semesters.')
        elif not s_ or not e_ or e_ <= s_:
            messages.error(request, 'Enter valid start and end dates.')
        else:
            Term.objects.create(academic_year=year, name=f'Semester {n}', start_date=s_, end_date=e_)
            messages.success(request, f'Semester {n} added.')
        return redirect(f'{request.path}?year={year.pk}')
    if request.method == 'POST' and action == 'add_term' and year:
        n = Term.objects.filter(academic_year=year, name__startswith='Term').count() + 1
        s, e = parse_date(request.POST.get('start') or ''), parse_date(request.POST.get('end') or '')
        if n > 3:
            messages.error(request, 'This year already has three terms.')
        elif not s or not e or e <= s:
            messages.error(request, 'Enter valid start and end dates.')
        else:
            Term.objects.create(academic_year=year, name=f'Term {n}', start_date=s, end_date=e)
            messages.success(request, f'Term {n} added.')
        return redirect(f'{request.path}?year={year.pk}')
    if request.method == 'POST' and action == 'create_exams' and year:
        created = 0
        max_marks = int(request.POST.get('maximum_marks') or 100)
        with transaction.atomic():
            for key in request.POST.getlist('make'):
                try:
                    tid, lid, series = key.split(':')
                    term = Term.objects.get(pk=tid, academic_year=year)
                    level = ClassLevel.objects.get(pk=lid)
                except (ValueError, Term.DoesNotExist, ClassLevel.DoesNotExist):
                    continue
                if series not in dict(PLAN_SERIES) or Examination.objects.filter(term=term, class_level=level, series=series).exists():
                    continue
                when = parse_date(request.POST.get(f'date_{tid}_{series}') or '') or _default_date(term, series)
                Examination.objects.create(name=f'{dict(PLAN_SERIES)[series]} {term.name}', series=series, academic_year=year, term=term, class_level=level,
                                           date=when, maximum_marks=max_marks, assessment_type='SUMMATIVE')
                created += 1
        messages.success(request, f'{created} exam{"s" if created != 1 else ""} created. Teachers can now enter marks under Assessments.' if created else 'Nothing new to create.')
        return redirect(f'{request.path}?year={year.pk}')
    terms = list(Term.objects.filter(academic_year=year).order_by('start_date')) if year else []
    levels = list(ClassLevel.objects.order_by('name'))
    from django.db.models import Count
    exams = Examination.objects.filter(academic_year=year).annotate(nmarks=Count('marks')) if year else []
    index = {}
    for ex in exams:
        index.setdefault((ex.term_id, ex.class_level_id, ex.series), ex)
    grid = []
    for t in terms:
        rows = []
        is_sem = t.name.startswith('Semester')
        for lv in levels:
            if (lv.level_type == 'TERTIARY') != is_sem:
                continue
            rows.append({'level': lv, 'cells': [{'series': code, 'label': label, 'exam': index.get((t.pk, lv.pk, code))} for code, label in PLAN_SERIES]})
        others = [ex for ex in exams if ex.term_id == t.pk and ex.series not in dict(PLAN_SERIES)]
        grid.append({'term': t, 'rows': rows, 'others': others, 'dates': {code: _default_date(t, code) for code, _ in PLAN_SERIES}})
    return render(request, 'analytics/planner.html', {'years': years, 'year': year, 'grid': grid, 'series': PLAN_SERIES, 'levels': levels,
                                                      'missing_terms': max(0, 3 - sum(1 for t in terms if t.name.startswith('Term'))) if has_terms and year else 0,
                                                      'next_term': sum(1 for t in terms if t.name.startswith('Term')) + 1, 'has_terms': has_terms, 'n_sem': n_sem, 'sem_range': list(range(1, n_sem + 1)),
                                                      'missing_semesters': max(0, n_sem - sum(1 for t in terms if t.name.startswith('Semester'))) if year else 0,
                                                      'next_semester': sum(1 for t in terms if t.name.startswith('Semester')) + 1})


@login_required
def teaching_assignments(request):
    """Who teaches what: every teacher's classes and subjects (main and co-teacher). Teachers see their own."""
    from collections import defaultdict
    is_admin = request_has_permission(request, 'staff.view') or request_has_permission(request, 'analytics.manage')
    me = StaffMember.objects.filter(user=request.user).first()
    if not is_admin and not me:
        raise Http404
    allocs = SubjectAllocation.objects.select_related('stream__class_level', 'subject', 'teacher').prefetch_related('co_teachers')
    load = defaultdict(list)
    for a in allocs:
        for t in a.all_teachers:
            load[t].append({'a': a, 'role': 'Main' if t.pk == a.teacher_id else 'Co-teacher'})
    teacher_id = request.GET.get('teacher') or ''
    staff = StaffMember.objects.filter(active=True).order_by('full_name')
    if not is_admin:
        staff = staff.filter(pk=me.pk)
        teacher_id = str(me.pk)
    rows = []
    for t in staff:
        if teacher_id and str(t.pk) != teacher_id:
            continue
        items = sorted(load.get(t, []), key=lambda x: (x['a'].stream.class_level.name, x['a'].stream.name, x['a'].subject.name))
        rows.append({'teacher': t, 'items': items, 'streams': len({i['a'].stream_id for i in items})})
    unassigned = []
    if is_admin:
        for st in Stream.objects.select_related('class_level').order_by('class_level__name', 'name'):
            have = {a.subject_id for a in allocs if a.stream_id == st.pk}
            missing = [s.name for s in Subject.objects.filter(class_level=st.class_level).distinct().order_by('name') if s.pk not in have]
            if missing:
                unassigned.append((st, missing))
    if request.GET.get('export') == 'xlsx':
        from io import BytesIO
        from openpyxl import Workbook
        from openpyxl.styles import Font
        wb = Workbook()
        ws = wb.active
        ws.title = 'Teaching assignments'
        ws.append(['Teacher', 'Staff no.', 'Class / grade', 'Stream', 'Subject', 'Role'])
        for c in ws[1]:
            c.font = Font(bold=True)
        for r in rows:
            for i in r['items']:
                ws.append([r['teacher'].full_name, r['teacher'].staff_number, str(i['a'].stream.class_level), i['a'].stream.name, i['a'].subject.name, i['role']])
        for col, w in zip('ABCDEF', (28, 12, 14, 12, 24, 12)):
            ws.column_dimensions[col].width = w
        buf = BytesIO()
        wb.save(buf)
        resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resp['Content-Disposition'] = 'attachment; filename="teaching-assignments.xlsx"'
        return resp
    return render(request, 'analytics/teaching_assignments.html', {'rows': rows, 'staff': StaffMember.objects.filter(active=True).order_by('full_name') if is_admin else [],
                                                                    'teacher_id': teacher_id, 'is_admin': is_admin, 'unassigned': unassigned,
                                                                    'can_edit': request_has_permission(request, 'analytics.manage')})
