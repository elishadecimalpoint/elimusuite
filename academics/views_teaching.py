"""Curriculum designs, lesson plans and class work (staff + learner portal)."""
import csv
import io
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Prefetch
from django.http import HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission
from school.models import Subject, ClassLevel, StaffMember, Student, Guardian, AuditEvent
from .forms import StrandForm, SubStrandForm, OutcomeForm, LessonPlanForm, ClassWorkForm, validate_upload
from .models import Strand, SubStrand, LearningOutcome, LessonPlan, ClassWork, ClassWorkSubmission


def _audit(request, action, model, ref, details=''):
    AuditEvent.objects.create(user=request.user, action=action, model_name=model, object_reference=str(ref),
                              details=details[:2000], ip_address=request.META.get('REMOTE_ADDR'))


# ------------------------------------------------------------------ Curriculum
@permission_required('curriculum.view')
def curriculum_home(request):
    subjects = Subject.objects.order_by('name')
    levels = ClassLevel.objects.order_by('name')
    subject = subjects.filter(pk=request.GET.get('subject') or 0).first()
    level = levels.filter(pk=request.GET.get('class_level') or 0).first()
    strands = Strand.objects.select_related('subject', 'class_level').prefetch_related(
        Prefetch('sub_strands', queryset=SubStrand.objects.prefetch_related('outcomes')))
    if subject:
        strands = strands.filter(subject=subject)
    if level:
        strands = strands.filter(class_level=level)
    can_manage = request_has_permission(request, 'curriculum.manage')
    forms = {}
    if can_manage:
        forms = {'strand': StrandForm(initial={'subject': subject, 'class_level': level}), 'sub': SubStrandForm(), 'outcome': OutcomeForm()}
        forms['sub'].fields['strand'].queryset = strands
        forms['outcome'].fields['sub_strand'].queryset = SubStrand.objects.filter(strand__in=strands).select_related('strand')
    return render(request, 'academics/curriculum.html', {'subjects': subjects, 'levels': levels, 'subject': subject, 'level': level,
                                                         'strands': strands[:200], 'can_manage': can_manage, 'forms': forms})


@permission_required('curriculum.manage')
@require_POST
def curriculum_add(request, kind):
    form_cls = {'strand': StrandForm, 'sub': SubStrandForm, 'outcome': OutcomeForm}.get(kind)
    if not form_cls:
        return redirect('curriculum_home')
    form = form_cls(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, 'Saved.')
    else:
        messages.error(request, 'Could not save: ' + '; '.join(f'{k}: {v[0]}' for k, v in form.errors.items()))
    return redirect(request.META.get('HTTP_REFERER') or 'curriculum_home')


@permission_required('curriculum.manage')
@require_POST
def curriculum_delete(request, kind, pk):
    model = {'strand': Strand, 'sub': SubStrand, 'outcome': LearningOutcome}.get(kind)
    if model:
        get_object_or_404(model, pk=pk).delete()
        messages.success(request, 'Deleted.')
    return redirect(request.META.get('HTTP_REFERER') or 'curriculum_home')


@permission_required('curriculum.manage')
@require_POST
def curriculum_import(request):
    """CSV columns: learning_area, class, strand, sub_strand, outcome_code, outcome[, lessons]."""
    upload = request.FILES.get('file')
    if not upload or not upload.name.lower().endswith('.csv') or upload.size > 2 * 1024 * 1024:
        messages.error(request, 'Upload a CSV file of up to 2 MB.')
        return redirect('curriculum_home')
    try:
        text = upload.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        messages.error(request, 'The CSV must be saved as UTF-8.')
        return redirect('curriculum_home')
    reader = csv.DictReader(io.StringIO(text))
    needed = {'learning_area', 'class', 'strand', 'sub_strand', 'outcome'}
    if not reader.fieldnames or not needed <= {f.strip().lower() for f in reader.fieldnames}:
        messages.error(request, 'CSV headers must include: learning_area, class, strand, sub_strand, outcome_code, outcome')
        return redirect('curriculum_home')
    subjects = {s.name.lower(): s for s in Subject.objects.all()}
    levels = {c.name.lower(): c for c in ClassLevel.objects.all()}
    errors, created = [], 0
    rows = [{k.strip().lower(): (v or '').strip() for k, v in row.items() if k} for row in reader]
    with transaction.atomic():
        for n, row in enumerate(rows, start=2):
            subject, level = subjects.get(row['learning_area'].lower()), levels.get(row['class'].lower())
            if not subject or not level:
                errors.append(f'Row {n}: unknown learning area or class')
                continue
            if not row['strand'] or not row['sub_strand'] or not row['outcome']:
                errors.append(f'Row {n}: strand, sub_strand and outcome are required')
                continue
            strand, _ = Strand.objects.get_or_create(subject=subject, class_level=level, name=row['strand'][:160])
            lessons = int(row.get('lessons') or 1) if (row.get('lessons') or '1').isdigit() else 1
            sub, _ = SubStrand.objects.get_or_create(strand=strand, name=row['sub_strand'][:160], defaults={'suggested_lessons': lessons})
            _o, made = LearningOutcome.objects.get_or_create(sub_strand=sub, description=row['outcome'], defaults={'code': row.get('outcome_code', '')[:20]})
            created += int(made)
        if errors and len(errors) == len(rows):
            transaction.set_rollback(True)
    if errors:
        messages.warning(request, f'{len(errors)} row(s) skipped: ' + '; '.join(errors[:5]))
    messages.success(request, f'Imported {created} learning outcome(s).')
    return redirect('curriculum_home')


# ------------------------------------------------------------------ Lesson plans
def _my_staff(request):
    return StaffMember.objects.filter(user=request.user).first()


def _can_lessonplans(request):
    return request_has_permission(request, 'lessonplans.manage') or request_has_permission(request, 'lessonplans.review')


def lessonplan_list(request):
    if not request.user.is_authenticated or not _can_lessonplans(request):
        return permission_required('lessonplans.manage')(lambda r: None)(request)
    reviewer = request_has_permission(request, 'lessonplans.review')
    me = _my_staff(request)
    plans = LessonPlan.objects.select_related('teacher', 'subject', 'class_level', 'stream')
    scope = request.GET.get('scope', 'review' if reviewer and not me else 'mine')
    if scope == 'mine' or not reviewer:
        plans = plans.filter(teacher=me) if me else plans.none()
    elif scope == 'review':
        plans = plans.filter(status='SUBMITTED')
    status = request.GET.get('status')
    if status:
        plans = plans.filter(status=status)
    return render(request, 'academics/lessonplan_list.html', {'plans': plans[:300], 'reviewer': reviewer, 'scope': scope, 'me': me,
                                                              'can_write': request_has_permission(request, 'lessonplans.manage')})


@permission_required('lessonplans.manage')
def lessonplan_edit(request, pk=None):
    me = _my_staff(request)
    if not me:
        messages.error(request, 'Your user account is not linked to a staff record. Ask the administrator to link it under Staff.')
        return redirect('lessonplan_list')
    plan = get_object_or_404(LessonPlan, pk=pk, teacher=me) if pk else None
    if plan and plan.status in ('SUBMITTED', 'APPROVED') and request.method == 'POST' and request.POST.get('action') != 'reflection':
        messages.error(request, 'Submitted or approved plans cannot be edited (you can still add a reflection).')
        return redirect('lessonplan_detail', pk=plan.pk)
    form = LessonPlanForm(request.POST or None, instance=plan)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.teacher = me
        if request.POST.get('action') == 'submit':
            obj.status = 'SUBMITTED'
        elif obj.status == 'RETURNED':
            obj.status = 'DRAFT'
        obj.save()
        messages.success(request, 'Lesson plan submitted for review.' if obj.status == 'SUBMITTED' else 'Lesson plan saved.')
        return redirect('lessonplan_detail', pk=obj.pk)
    return render(request, 'academics/lessonplan_form.html', {'form': form, 'plan': plan,
                                                              'ai_enabled': request_has_permission(request, 'ai.use')})


def lessonplan_detail(request, pk):
    if not request.user.is_authenticated or not _can_lessonplans(request):
        return permission_required('lessonplans.manage')(lambda r: None)(request)
    plan = get_object_or_404(LessonPlan.objects.select_related('teacher', 'subject', 'class_level', 'stream', 'sub_strand__strand'), pk=pk)
    reviewer = request_has_permission(request, 'lessonplans.review')
    me = _my_staff(request)
    if not reviewer and plan.teacher != me:
        return HttpResponseForbidden('You can only view your own lesson plans.')
    if request.method == 'POST':
        action = request.POST.get('action')
        if action in ('approve', 'return') and reviewer and plan.status == 'SUBMITTED':
            plan.status = 'APPROVED' if action == 'approve' else 'RETURNED'
            plan.reviewer, plan.reviewer_comment = request.user, request.POST.get('comment', '').strip()[:2000]
            plan.save()
            _audit(request, f'Lesson plan {plan.status.lower()}', 'LessonPlan', plan.pk)
            messages.success(request, 'Lesson plan approved.' if action == 'approve' else 'Returned to the teacher for changes.')
        elif action == 'reflection' and plan.teacher == me:
            plan.reflection = request.POST.get('reflection', '').strip()[:4000]
            plan.save(update_fields=['reflection', 'updated_at'])
            messages.success(request, 'Reflection saved.')
        return redirect('lessonplan_detail', pk=plan.pk)
    return render(request, 'academics/lessonplan_detail.html', {'plan': plan, 'reviewer': reviewer, 'mine': plan.teacher == me})


# ------------------------------------------------------------------ Class work
@permission_required('classwork.manage')
def classwork_list(request):
    works = ClassWork.objects.select_related('subject', 'class_level', 'stream').annotate(n_sub=Count('submissions'))
    form = ClassWorkForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        work = form.save(commit=False)
        work.created_by = request.user
        work.save()
        messages.success(request, f'"{work.title}" set for {work.class_level}{" " + work.stream.name if work.stream else ""}.')
        return redirect('classwork_detail', pk=work.pk)
    return render(request, 'academics/classwork_list.html', {'works': works[:200], 'form': form})


@permission_required('classwork.manage')
def classwork_detail(request, pk):
    work = get_object_or_404(ClassWork.objects.select_related('subject', 'class_level', 'stream'), pk=pk)
    subs = {s.student_id: s for s in work.submissions.select_related('student')}
    if request.method == 'POST':
        with transaction.atomic():
            for student in work.eligible_students():
                raw = request.POST.get(f'score_{student.pk}', '').strip()
                fb = request.POST.get(f'feedback_{student.pk}', '').strip()[:2000]
                if not raw and not fb:
                    continue
                try:
                    score = Decimal(raw) if raw else None
                except InvalidOperation:
                    messages.error(request, f'{student.full_name}: score must be a number.')
                    continue
                if score is not None and (score < 0 or (work.max_marks and score > work.max_marks)):
                    messages.error(request, f'{student.full_name}: score must be between 0 and {work.max_marks}.')
                    continue
                sub = subs.get(student.pk) or ClassWorkSubmission(work=work, student=student, submitted_at=timezone.now())
                sub.score, sub.feedback, sub.marked_by = score, fb, request.user
                sub.save()
        messages.success(request, 'Marks and feedback saved.')
        return redirect('classwork_detail', pk=work.pk)
    rows = [{'student': s, 'sub': subs.get(s.pk)} for s in work.eligible_students().order_by('last_name', 'first_name')]
    return render(request, 'academics/classwork_detail.html', {'work': work, 'rows': rows, 'submitted': len(subs)})


@permission_required('classwork.manage')
@require_POST
def classwork_delete(request, pk):
    work = get_object_or_404(ClassWork, pk=pk)
    if work.submissions.exists():
        messages.error(request, 'Learners have submitted work; it cannot be deleted. Turn off submissions instead.')
        return redirect('classwork_detail', pk=pk)
    work.delete()
    messages.success(request, 'Deleted.')
    return redirect('classwork_list')


def _portal_learners(request):
    student = Student.objects.filter(user=request.user).first()
    if student:
        return [student], student
    guardian = Guardian.objects.filter(user=request.user).first()
    return (list(guardian.students.filter(status='ACTIVE')) if guardian else []), None


@permission_required('portal.view')
def portal_classwork(request):
    learners, me = _portal_learners(request)
    rows = []
    for s in learners:
        works = ClassWork.objects.filter(class_level=s.class_level).filter(Q(stream__isnull=True) | Q(stream=s.stream)).select_related('subject')
        subs = {x.work_id: x for x in ClassWorkSubmission.objects.filter(student=s)}
        rows += [{'student': s, 'work': w, 'sub': subs.get(w.pk)} for w in works[:100]]
    return render(request, 'academics/portal_classwork.html', {'rows': rows, 'is_learner': bool(me)})


@permission_required('portal.view')
def portal_classwork_submit(request, pk):
    learners, me = _portal_learners(request)
    if not me:
        return HttpResponseForbidden('Only learners can submit work.')
    work = get_object_or_404(ClassWork, pk=pk, class_level=me.class_level)
    if work.stream_id and work.stream_id != me.stream_id:
        return HttpResponseForbidden('This work is for another stream.')
    sub = ClassWorkSubmission.objects.filter(work=work, student=me).first()
    if request.method == 'POST':
        if not work.accepts_submissions:
            messages.error(request, 'This work is not accepting submissions.')
        elif sub and sub.score is not None:
            messages.error(request, 'Your work has already been marked.')
        else:
            f = request.FILES.get('attachment')
            try:
                validate_upload(f)
            except Exception as exc:
                messages.error(request, '; '.join(getattr(exc, 'messages', [str(exc)])))
                return redirect('portal_classwork_submit', pk=pk)
            sub = sub or ClassWorkSubmission(work=work, student=me)
            sub.text = request.POST.get('text', '').strip()[:20000]
            if f:
                sub.attachment = f
            sub.submitted_at = timezone.now()
            sub.save()
            messages.success(request, 'Submitted.' + (' (after the due date)' if sub.is_late else ''))
            return redirect('portal_classwork')
    return render(request, 'academics/portal_classwork_submit.html', {'work': work, 'sub': sub})


# ------------------------------------------------------------------ Protected file downloads
def _send_file(field):
    from django.http import FileResponse, Http404
    import os
    if not field:
        raise Http404
    try:
        return FileResponse(field.open('rb'), as_attachment=True, filename=os.path.basename(field.name))
    except (FileNotFoundError, ValueError):
        raise Http404


def classwork_file(request, pk):
    if not request.user.is_authenticated:
        return redirect('login')
    work = get_object_or_404(ClassWork, pk=pk)
    if not request_has_permission(request, 'classwork.manage'):
        learners, _me = _portal_learners(request)
        if not any(s.class_level_id == work.class_level_id and (not work.stream_id or s.stream_id == work.stream_id) for s in learners):
            return HttpResponseForbidden('Not available to you.')
    return _send_file(work.attachment)


def submission_file(request, pk):
    if not request.user.is_authenticated:
        return redirect('login')
    sub = get_object_or_404(ClassWorkSubmission, pk=pk)
    if not request_has_permission(request, 'classwork.manage'):
        learners, _me = _portal_learners(request)
        if sub.student_id not in {s.pk for s in learners}:
            return HttpResponseForbidden('Not available to you.')
    return _send_file(sub.attachment)
