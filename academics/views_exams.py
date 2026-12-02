"""Online exams: builder (designer / preview / JSON), learner sitting, marking and results."""
import csv
import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Max, Avg
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission
from school.models import AuditEvent, Guardian, Student
from .forms import OnlineExamForm, QuestionForm, format_correct
from .models import OnlineExam, Question, ExamAttempt, ExamAnswer
from . import services


def _audit(request, action, ref, details=''):
    AuditEvent.objects.create(user=request.user, action=action, model_name='OnlineExam', object_reference=str(ref),
                              details=details[:2000], ip_address=request.META.get('REMOTE_ADDR'))


@permission_required('onlineexams.manage')
def exam_list(request):
    exams = (OnlineExam.objects.select_related('class_level', 'stream', 'subject')
             .annotate(n_questions=Count('questions', distinct=True), n_attempts=Count('attempts', distinct=True)))
    return render(request, 'academics/exam_list.html', {'exams': exams})


@permission_required('onlineexams.manage')
def exam_edit(request, pk=None):
    exam = get_object_or_404(OnlineExam, pk=pk) if pk else None
    tab = request.GET.get('tab', 'designer')
    form = OnlineExamForm(request.POST or None, instance=exam)
    for field in form.fields.values():
        field.widget.attrs['form'] = 'examForm'
    if request.method == 'POST' and request.POST.get('form') == 'exam':
        if form.is_valid():
            obj = form.save(commit=False)
            if not obj.pk:
                obj.created_by = request.user
            obj.save()
            _audit(request, 'Saved online exam', obj.pk, obj.title)
            messages.success(request, 'Exam saved.')
            return redirect('exam_edit', pk=obj.pk)
    qform = QuestionForm()
    edit_q = None
    if exam and request.GET.get('q'):
        edit_q = get_object_or_404(Question, pk=request.GET['q'], exam=exam)
        qform = QuestionForm(instance=edit_q)
    json_text = json.dumps(exam_to_json(exam), indent=2) if exam else ''
    ai_draft = False
    if exam and request.GET.get('draft') and request.session.get(f'ai_draft_{exam.pk}'):
        json_text, ai_draft = request.session.pop(f'ai_draft_{exam.pk}'), True
    return render(request, 'academics/exam_edit.html', {
        'exam': exam, 'form': form, 'qform': qform, 'edit_q': edit_q, 'tab': tab, 'json_text': json_text,
        'questions': exam.questions.all() if exam else [], 'ai_draft': ai_draft,
        'preview_items': [{'q': q, 'saved': None} for q in exam.questions.all()] if exam else [],
        'ai_enabled': request_has_permission(request, 'ai.use'),
    })


@permission_required('onlineexams.manage')
@require_POST
def question_save(request, exam_pk, pk=None):
    exam = get_object_or_404(OnlineExam, pk=exam_pk)
    question = get_object_or_404(Question, pk=pk, exam=exam) if pk else None
    if exam.attempts.exclude(status='IN_PROGRESS').exists() and not exam.is_practice and question:
        messages.warning(request, 'Learners have already submitted this exam. Changing questions affects only future marking.')
    form = QuestionForm(request.POST, instance=question)
    if form.is_valid():
        q = form.save(commit=False)
        q.exam = exam
        q.school = exam.school
        if not q.pk:
            q.order = (exam.questions.aggregate(m=Max('order'))['m'] or 0) + 1
        try:
            q.full_clean()
            q.save()
            messages.success(request, f'Question {q.order} saved.')
        except Exception as exc:  # ValidationError from model.clean
            messages.error(request, '; '.join(getattr(exc, 'messages', [str(exc)])))
    else:
        messages.error(request, 'Fix the question: ' + '; '.join(f'{k}: {v[0]}' for k, v in form.errors.items()))
    return redirect(f'/online-exams/{exam.pk}/edit/?tab=designer')


@permission_required('onlineexams.manage')
@require_POST
def question_action(request, exam_pk, pk, action):
    exam = get_object_or_404(OnlineExam, pk=exam_pk)
    q = get_object_or_404(Question, pk=pk, exam=exam)
    questions = list(exam.questions.all())
    i = questions.index(q)
    if action == 'delete':
        if q.answers.exists():
            messages.error(request, 'This question already has learner answers and cannot be deleted.')
        else:
            q.delete()
    elif action in ('up', 'down'):
        j = i - 1 if action == 'up' else i + 1
        if 0 <= j < len(questions):
            questions[i], questions[j] = questions[j], questions[i]
    with transaction.atomic():
        for n, item in enumerate([x for x in questions if x.pk and Question.objects.filter(pk=x.pk).exists()], start=1):
            if item.order != n:
                item.order = n
                item.save(update_fields=['order', 'updated_at'])
    return redirect(f'/online-exams/{exam.pk}/edit/?tab=designer')


def exam_to_json(exam):
    if not exam:
        return {}
    return {
        'title': exam.title, 'timeAllowed': exam.time_allowed, 'practice': exam.is_practice,
        'learningOutcome': exam.learning_outcome,
        'questions': [{'type': q.kind, 'text': q.text, 'options': q.options, 'correct': q.correct,
                       'marks': float(q.marks), 'explanation': q.explanation} for q in exam.questions.all()],
    }


@permission_required('onlineexams.manage')
@require_POST
def exam_json_import(request, pk):
    exam = get_object_or_404(OnlineExam, pk=pk)
    try:
        data = json.loads(request.POST.get('json', ''))
        items = data['questions'] if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError('"questions" must be a list')
        kinds = dict(Question.KIND)
        built = []
        for n, item in enumerate(items, start=1):
            kind = str(item.get('type', 'SINGLE')).upper()
            if kind not in kinds:
                raise ValueError(f'Question {n}: unknown type {kind}')
            q = Question(exam=exam, school=exam.school, order=n, kind=kind, text=str(item.get('text', '')).strip(),
                         options=[str(o) for o in item.get('options', [])], correct=item.get('correct', []) or [],
                         marks=Decimal(str(item.get('marks', 1))), explanation=str(item.get('explanation', '')))
            if not q.text:
                raise ValueError(f'Question {n} has no text')
            q.full_clean(exclude=['exam', 'school'])
            built.append(q)
        with transaction.atomic():
            if request.POST.get('mode') == 'replace':
                if ExamAnswer.objects.filter(question__exam=exam).exists():
                    raise ValueError('Learners have answered this exam; use "append" instead of replace.')
                exam.questions.all().delete()
                start = 0
            else:
                start = exam.questions.aggregate(m=Max('order'))['m'] or 0
            for q in built:
                q.order += start
                q.save()
        _audit(request, 'Imported exam questions (JSON)', exam.pk, f'{len(built)} questions')
        messages.success(request, f'Imported {len(built)} question(s).')
    except (ValueError, KeyError, TypeError, InvalidOperation, json.JSONDecodeError) as exc:
        messages.error(request, f'Could not import JSON: {exc}')
    except Exception as exc:
        messages.error(request, 'Could not import JSON: ' + '; '.join(getattr(exc, 'messages', [str(exc)])))
    return redirect(f'/online-exams/{exam.pk}/edit/?tab=json')


@permission_required('onlineexams.manage')
@require_POST
def exam_status(request, pk):
    exam = get_object_or_404(OnlineExam, pk=pk)
    target = request.POST.get('status')
    if target == 'OPEN' and not exam.questions.exists():
        messages.error(request, 'Add at least one question before opening the exam.')
    elif target in dict(OnlineExam.STATUS):
        exam.status = target
        exam.save(update_fields=['status', 'updated_at'])
        _audit(request, f'Online exam status {target}', exam.pk)
        messages.success(request, f'Exam is now {exam.get_status_display().lower()}.')
    return redirect('exam_edit', pk=exam.pk)


@permission_required('onlineexams.manage')
def exam_results(request, pk):
    exam = get_object_or_404(OnlineExam.objects.select_related('class_level', 'subject'), pk=pk)
    services.expire_overdue(exam)
    attempts = exam.attempts.select_related('student').order_by('student__last_name', '-started_at')
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="online-exam-{exam.pk}-results.csv"'
        w = csv.writer(resp)
        w.writerow(['Admission no.', 'Learner', 'Started', 'Submitted', 'Status', 'Score', 'Out of', 'Percent'])
        for a in attempts:
            w.writerow([a.student.admission_number, a.student.full_name, a.started_at, a.submitted_at or '',
                        a.get_status_display(), a.score if a.score is not None else '', a.max_score, a.percentage or ''])
        return resp
    stats = attempts.exclude(status='IN_PROGRESS').aggregate(avg=Avg('score'), n=Count('id'))
    sat = set(attempts.values_list('student_id', flat=True))
    not_sat = exam.eligible_students().exclude(pk__in=sat).order_by('last_name')
    return render(request, 'academics/exam_results.html', {'exam': exam, 'attempts': attempts, 'stats': stats, 'not_sat': not_sat})


@permission_required('onlineexams.manage')
def attempt_mark(request, pk):
    attempt = get_object_or_404(ExamAttempt.objects.select_related('exam', 'student'), pk=pk)
    answers = attempt.answers.select_related('question').order_by('question__order')
    if request.method == 'POST':
        with transaction.atomic():
            for ans in answers:
                raw = request.POST.get(f'award_{ans.pk}', '').strip()
                if raw == '':
                    continue
                try:
                    val = Decimal(raw)
                except InvalidOperation:
                    messages.error(request, f'Q{ans.question.order}: enter a number.')
                    continue
                if val < 0 or val > ans.question.marks:
                    messages.error(request, f'Q{ans.question.order}: marks must be between 0 and {ans.question.marks}.')
                    continue
                ans.awarded = val
                ans.feedback = request.POST.get(f'feedback_{ans.pk}', '').strip()[:255]
                ans.save(update_fields=['awarded', 'feedback', 'updated_at'])
            attempt.recalculate()
            services.sync_to_marks(attempt)
        _audit(request, 'Marked online exam attempt', attempt.pk, f'score {attempt.score}/{attempt.max_score}')
        messages.success(request, 'Marks saved.')
        return redirect('attempt_mark', pk=attempt.pk)
    rows = [{'a': a, 'q': a.question, 'given': describe_response(a.question, a.response), 'correct': describe_correct(a.question)} for a in answers]
    return render(request, 'academics/attempt_mark.html', {'attempt': attempt, 'rows': rows})


# ----------------------------------------------------------- learner (portal) side
def _learner(request):
    """The learner taking exams: a student user, or a guardian's selected child (view only)."""
    return Student.objects.filter(user=request.user, status='ACTIVE').first()


@permission_required('portal.view')
def learner_exam_list(request):
    student = _learner(request)
    guardian = Guardian.objects.filter(user=request.user).first()
    students = [student] if student else list(guardian.students.filter(status='ACTIVE')) if guardian else []
    services.expire_overdue()
    rows = []
    for s in students:
        exams = OnlineExam.objects.filter(class_level=s.class_level).exclude(status='DRAFT').select_related('subject')
        for e in exams:
            if e.stream_id and e.stream_id != s.stream_id:
                continue
            attempts = list(e.attempts.filter(student=s))
            rows.append({'student': s, 'exam': e, 'attempts': attempts, 'available': e.is_available(),
                         'can_start': bool(student) and e.is_available() and (e.is_practice or not attempts),
                         'in_progress': next((a for a in attempts if a.status == 'IN_PROGRESS'), None)})
    return render(request, 'academics/learner_exam_list.html', {'rows': rows, 'is_learner': bool(student)})


@permission_required('portal.view')
@require_POST
def learner_exam_start(request, pk):
    student = _learner(request)
    if not student:
        return HttpResponseForbidden('Only learners can sit online exams. Parents can view results.')
    exam = get_object_or_404(OnlineExam, pk=pk, class_level=student.class_level)
    if exam.stream_id and exam.stream_id != student.stream_id:
        return HttpResponseForbidden('This exam is for a different stream.')
    services.expire_overdue(exam)
    current = exam.attempts.filter(student=student, status='IN_PROGRESS').first()
    if current:
        return redirect('learner_exam_take', pk=current.pk)
    if not exam.is_available():
        messages.error(request, 'This exam is not open right now.')
        return redirect('learner_exam_list')
    if not exam.is_practice and exam.attempts.filter(student=student).exists():
        messages.error(request, 'You have already sat this exam.')
        return redirect('learner_exam_list')
    attempt = services.start_attempt(exam, student)
    return redirect('learner_exam_take', pk=attempt.pk)


@permission_required('portal.view')
def learner_exam_take(request, pk):
    student = _learner(request)
    attempt = get_object_or_404(ExamAttempt.objects.select_related('exam__subject'), pk=pk, student=student) if student else None
    if not attempt:
        return HttpResponseForbidden('Not your exam attempt.')
    if attempt.status != 'IN_PROGRESS':
        return redirect('learner_exam_result', pk=attempt.pk)
    if attempt.seconds_left <= 0:
        services.submit_attempt(attempt, request.POST, auto=True)
        messages.info(request, 'Time is up. Your answers were submitted automatically.')
        return redirect('learner_exam_result', pk=attempt.pk)
    if request.method == 'POST':
        if request.POST.get('action') == 'autosave':
            services.save_answers(attempt, request.POST)
            return JsonResponse({'ok': True, 'seconds_left': attempt.seconds_left})
        services.submit_attempt(attempt, request.POST)
        return redirect('learner_exam_result', pk=attempt.pk)
    by_id = {q.pk: q for q in attempt.exam.questions.all()}
    order = [by_id[i] for i in attempt.question_order if i in by_id] + [q for i, q in by_id.items() if i not in attempt.question_order]
    saved = {a.question_id: a.response for a in attempt.answers.all()}
    items = [{'q': q, 'saved': saved.get(q.pk), 'saved_json': json.dumps(saved.get(q.pk))} for q in order]
    return render(request, 'academics/learner_exam_take.html', {'attempt': attempt, 'items': items, 'preview': False})


@permission_required('portal.view')
def learner_exam_result(request, pk):
    student = _learner(request)
    guardian = Guardian.objects.filter(user=request.user).first()
    attempt = get_object_or_404(ExamAttempt.objects.select_related('exam', 'student'), pk=pk)
    allowed = (student and attempt.student_id == student.pk) or (guardian and guardian.students.filter(pk=attempt.student_id).exists())
    if not allowed:
        return HttpResponseForbidden('Not your exam attempt.')
    show = attempt.exam.show_answers_after and attempt.status != 'IN_PROGRESS'
    rows = [{'a': a, 'q': a.question, 'given': describe_response(a.question, a.response),
             'correct': describe_correct(a.question)} for a in attempt.answers.select_related('question').order_by('question__order')]
    return render(request, 'academics/learner_exam_result.html', {'attempt': attempt, 'rows': rows, 'show_answers': show})


def describe_response(q, response):
    if response in (None, '', []):
        return '— no answer —'
    if q.kind in ('SINGLE', 'TRUE_FALSE'):
        try:
            return q.options[int(response)]
        except (IndexError, ValueError, TypeError):
            return str(response)
    if q.kind == 'MULTI':
        return ', '.join(q.options[i] for i in response if isinstance(i, int) and 0 <= i < len(q.options))
    return str(response)


def describe_correct(q):
    if not q.correct:
        return ''
    if q.kind in ('SINGLE', 'TRUE_FALSE', 'MULTI'):
        return ', '.join(q.options[i] for i in q.correct if isinstance(i, int) and 0 <= i < len(q.options))
    return format_correct(q)
