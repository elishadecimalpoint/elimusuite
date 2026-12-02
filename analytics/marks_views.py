"""Marks entry for written exams, projects or both — on screen or by Excel upload."""
import io
import re

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from school.access_control import permission_required
from school.models import Examination, Subject, Student, Mark, ComponentMark, StaffMember
from .components import parse_value, save_entry, combined_percent, ComponentError, out_of, recompute_subject


def _subjects(exam):
    subs = Subject.objects.filter(Q(class_level=exam.class_level) | Q(class_level__isnull=True)).distinct().order_by('code', 'name')
    return list(subs) or list(Subject.objects.filter(pk__in=Mark.objects.filter(examination=exam).values('subject_id')))


def _students(exam, stream_id=None):
    qs = Student.objects.filter(status='ACTIVE', class_level=exam.class_level).select_related('stream').order_by('stream__name', 'last_name', 'first_name')
    if stream_id:
        qs = qs.filter(stream_id=stream_id)
    return list(qs)


def _existing(exam, subject, students):
    comps = {c.student_id: c for c in ComponentMark.objects.filter(examination=exam, subject=subject, student__in=students)}
    marks = {m.student_id: m for m in Mark.objects.filter(examination=exam, subject=subject, student__in=students)}
    out = {}
    for st in students:
        c, m = comps.get(st.pk), marks.get(st.pk)
        if c:
            out[st.pk] = {'written': c.written, 'project': c.project, 'status': c.status}
        elif m:  # marks entered before components existed count as the written exam
            out[st.pk] = {'written': None if m.status else m.score, 'project': None, 'status': m.status}
        else:
            out[st.pk] = {'written': None, 'project': None, 'status': ''}
        out[st.pk]['score'] = m.score if m and not m.status else None
    return out


@permission_required('exams.marks')
def marks_entry(request, pk):
    exam = get_object_or_404(Examination.objects.select_related('class_level', 'term', 'academic_year'), pk=pk)
    subjects = _subjects(exam)
    subject = next((s for s in subjects if str(s.pk) == (request.POST.get('subject') or request.GET.get('subject') or '')), subjects[0] if subjects else None)
    stream_id = request.GET.get('stream') or request.POST.get('stream') or ''
    students = _students(exam, stream_id if stream_id.isdigit() else None)
    teacher = StaffMember.objects.filter(user=request.user).first()
    mode = exam.component_mode
    if request.GET.get('template') == 'xlsx':
        return _template(exam, subjects if request.GET.get('all') else [subject], _students(exam))
    if request.method == 'POST' and request.POST.get('action') == 'upload':
        return _upload(request, exam, subjects, subject, teacher)
    if request.method == 'POST' and request.POST.get('action') == 'out_of' and subject:
        return _set_out_of(request, exam, subject, stream_id)
    w_max, p_max = out_of(exam, subject) if subject else (exam.maximum_marks, exam.project_maximum)
    if request.method == 'POST' and subject:
        errors, saved = [], 0
        with transaction.atomic():
            for st in students:
                try:
                    status = (request.POST.get(f's_{st.pk}') or '').upper()
                    w = parse_value(request.POST.get(f'w_{st.pk}'), w_max, f'{st.full_name} written') if mode in ('WRITTEN', 'BOTH') else None
                    p = parse_value(request.POST.get(f'p_{st.pk}'), p_max, f'{st.full_name} project') if mode in ('PROJECT', 'BOTH') else None
                except ComponentError as exc:
                    errors.append(str(exc))
                    continue
                before = ComponentMark.objects.filter(examination=exam, student=st, subject=subject).exists() or Mark.objects.filter(examination=exam, student=st, subject=subject).exists()
                result = save_entry(exam, st, subject, w, p, status if status in ('X', 'Y') else '', teacher)
                if result != 'cleared' or before:
                    saved += 1
        for e in errors[:15]:
            messages.error(request, e)
        if saved:
            messages.success(request, f'{subject.name}: {saved} learner{"s" if saved != 1 else ""} saved.')
        return redirect(f"{request.path}?subject={subject.pk}" + (f"&stream={stream_id}" if stream_id else ''))
    existing = _existing(exam, subject, students) if subject else {}
    entered = sum(1 for v in existing.values() if v['score'] is not None or v['status'])
    streams = sorted({s.stream for s in _students(exam) if s.stream}, key=lambda s: s.name)
    rows = [{'student': st, **existing.get(st.pk, {})} for st in students]
    for r in rows:
        r['pct'] = (r['score'] * 100 / exam.maximum_marks) if r.get('score') is not None and exam.maximum_marks else None
    return render(request, 'analytics/marks_entry.html', {'exam': exam, 'w_max': w_max, 'p_max': p_max,
                                                          'custom_out_of': (w_max, p_max) != (exam.maximum_marks, exam.project_maximum), 'subjects': subjects, 'subject': subject, 'rows': rows, 'mode': mode,
                                                          'streams': streams, 'stream_id': stream_id, 'entered': entered, 'total': len(students),
                                                          'papers': getattr(getattr(exam.class_level, 'paper_rule', None), 'papers_to_sit', None)})


def _template(exam, subjects, students):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    wb.remove(wb.active)
    mode = exam.component_mode
    for subject in subjects:
        if not subject:
            continue
        ws = wb.create_sheet(re.sub(r'[\[\]\*\?/\\:]', '-', f'{subject.code or ""} {subject.name}'.strip())[:31])
        ws.append([f'{exam.class_level.name} · {exam.name} · {exam.term.name} {exam.academic_year.name}', '', '', f'SUBJECT_ID={subject.pk}'])
        ws['A1'].font = Font(bold=True)
        head = ['Adm no.', 'Learner', 'Stream']
        sw, sp = out_of(exam, subject)
        if mode in ('WRITTEN', 'BOTH'):
            head.append(f'Written (out of {sw})')
        if mode in ('PROJECT', 'BOTH'):
            head.append(f'Project (out of {sp})')
        ws.append(head)
        for c in ws[2]:
            c.font = Font(bold=True)
            c.fill = PatternFill('solid', fgColor='E8F5E9')
        existing = _existing(exam, subject, students)
        for st in students:
            e = existing.get(st.pk, {})
            row = [st.admission_number, st.full_name, st.stream.name if st.stream else '']
            if mode in ('WRITTEN', 'BOTH'):
                row.append(e.get('status') or (float(e['written']) if e.get('written') is not None else None))
            if mode in ('PROJECT', 'BOTH'):
                row.append(e.get('status') if mode == 'PROJECT' and e.get('status') else (float(e['project']) if e.get('project') is not None else None))
            ws.append(row)
        ws.column_dimensions['A'].width, ws.column_dimensions['B'].width, ws.column_dimensions['C'].width = 16, 30, 12
        ws.column_dimensions['D'].width = ws.column_dimensions['E'].width = 20
        ws.append([])
        ws.append(['Type a number, X (absent) or Y (irregularity). Leave blank if not entered. Do not change the Adm no. column.'])
    buf = io.BytesIO()
    wb.save(buf)
    name = f"marks-{exam.class_level.name}-{exam.name}".replace(' ', '_') + ('' if len(subjects) > 1 else f"-{subjects[0].name.replace(' ', '_')}") + '.xlsx'
    resp = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{name}"'
    return resp


def _upload(request, exam, subjects, subject, teacher):
    from openpyxl import load_workbook
    f = request.FILES.get('file')
    back = f"{request.path}?subject={subject.pk}" if subject else request.path
    if not f or not f.name.lower().endswith('.xlsx'):
        messages.error(request, 'Choose the Excel (.xlsx) file downloaded from this page.')
        return redirect(back)
    if f.size > 5 * 1024 * 1024:
        messages.error(request, 'The file is larger than 5 MB.')
        return redirect(back)
    try:
        wb = load_workbook(f, data_only=True, read_only=True)
    except Exception:
        messages.error(request, 'That file could not be read as an Excel workbook.')
        return redirect(back)
    by_id = {s.pk: s for s in subjects}
    by_name = {s.name.lower(): s for s in subjects}
    by_code = {(s.code or '').lower(): s for s in subjects if s.code}
    students = {s.admission_number.strip().upper(): s for s in _students(exam)}
    mode = exam.component_mode
    saved, errors, unknown = 0, [], 0
    with transaction.atomic():
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True))
            if len(rows) < 3:
                continue
            target = None
            for cell in rows[0]:
                m = re.match(r'SUBJECT_ID=(\d+)', str(cell or ''))
                if m:
                    target = by_id.get(int(m.group(1)))
            if not target:
                title = ws.title.lower().strip()
                target = by_name.get(title) or by_code.get(title.split(' ')[0]) or by_name.get(' '.join(title.split(' ')[1:]))
            if not target and len(wb.worksheets) == 1:
                target = subject
            if not target:
                errors.append(f'Sheet “{ws.title}”: could not tell which subject it is.')
                continue
            header = [str(h or '').lower() for h in rows[1]]
            wi = next((i for i, h in enumerate(header) if h.startswith('written')), None)
            pi = next((i for i, h in enumerate(header) if h.startswith('project')), None)
            sw, sp = out_of(exam, target)
            for r in rows[2:]:
                if not r or not r[0]:
                    continue
                st = students.get(str(r[0]).strip().upper())
                if not st:
                    if str(r[0]).lower().startswith('type a number'):
                        continue
                    unknown += 1
                    continue
                try:
                    w = parse_value(r[wi] if wi is not None and wi < len(r) else None, sw, f'{target.name} {st.admission_number} written') if mode in ('WRITTEN', 'BOTH') else None
                    p = parse_value(r[pi] if pi is not None and pi < len(r) else None, sp, f'{target.name} {st.admission_number} project') if mode in ('PROJECT', 'BOTH') else None
                except ComponentError as exc:
                    errors.append(str(exc))
                    continue
                if w is None and p is None:
                    continue
                save_entry(exam, st, target, w, p, '', teacher)
                saved += 1
    for e in errors[:15]:
        messages.error(request, e)
    if unknown:
        messages.warning(request, f'{unknown} row(s) had an admission number not in {exam.class_level.name}; they were skipped.')
    messages.success(request, f'Upload complete: {saved} mark{"s" if saved != 1 else ""} saved.')
    return redirect(back)


def _set_out_of(request, exam, subject, stream_id):
    """The subject teacher sets what this subject was marked out of; marks already entered are re-converted."""
    from .models import SubjectOutOf
    back = f"{request.path}?subject={subject.pk}" + (f"&stream={stream_id}" if stream_id else '')
    vals = {}
    for key, field in (('written_out_of', 'written_out_of'), ('project_out_of', 'project_out_of')):
        raw = (request.POST.get(key) or '').strip()
        if raw == '':
            vals[field] = None
            continue
        if not raw.isdigit() or not 1 <= int(raw) <= 1000:
            messages.error(request, '"Out of" must be a whole number from 1 to 1000.')
            return redirect(back)
        vals[field] = int(raw)
    w_new = vals.get('written_out_of') or exam.maximum_marks
    over = ComponentMark.objects.filter(examination=exam, subject=subject, written__gt=w_new).count()
    if over:
        messages.error(request, f'{over} learner(s) already have a written mark above {w_new}. Correct those marks first.')
        return redirect(back)
    SubjectOutOf.objects.update_or_create(examination=exam, subject=subject, defaults={**vals, 'set_by': request.user})
    n = recompute_subject(exam, subject)
    messages.success(request, f'{subject.name} is now marked out of {w_new}' + (f' (project out of {vals["project_out_of"]})' if vals.get('project_out_of') else '')
                     + f'. Marks are converted to percentages for analysis{f"; {n} existing mark(s) re-converted" if n else ""}.')
    return redirect(back)
