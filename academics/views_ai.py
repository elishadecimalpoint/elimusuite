import json

from django.contrib import messages
from django.shortcuts import render, get_object_or_404, redirect

from school.access_control import permission_required
from school.models import Subject, ClassLevel
from .ai import AIError, ai_configured, draft_questions, draft_text
from .models import OnlineExam, AIDraftLog


@permission_required('ai.use')
def ai_drafting(request):
    """General AI drafting desk: questions, lesson plans and remarks."""
    result, error = None, None
    purpose = request.POST.get('purpose', 'questions')
    if request.method == 'POST':
        log = AIDraftLog(user=request.user, purpose=purpose, prompt='')
        try:
            if purpose == 'questions':
                data, raw = draft_questions(subject=request.POST.get('subject', ''), class_name=request.POST.get('class_name', ''),
                                            topic=request.POST.get('topic', ''), count=request.POST.get('count', 5) or 5,
                                            kinds=request.POST.get('kinds', 'SINGLE'), difficulty=request.POST.get('difficulty', 'medium'))
                result = json.dumps(data, indent=2)
                log.prompt = request.POST.get('topic', '')
            else:
                log.prompt = request.POST.get('prompt', '')
                result = draft_text(purpose, log.prompt)
            log.response, log.success = result, True
        except AIError as exc:
            error = str(exc)
            log.response = error
        log.provider = 'configured' if ai_configured() else 'none'
        log.save()
    return render(request, 'academics/ai_drafting.html', {
        'configured': ai_configured(), 'result': result, 'error': error, 'purpose': purpose, 'post': request.POST,
        'subjects': Subject.objects.order_by('name'), 'levels': ClassLevel.objects.order_by('name'),
        'recent': AIDraftLog.objects.filter(user=request.user).order_by('-created_at')[:8],
    })


@permission_required('onlineexams.manage')
def exam_ai_draft(request, pk):
    """Draft questions for one exam; the result lands in the JSON tab for review before import."""
    exam = get_object_or_404(OnlineExam.objects.select_related('subject', 'class_level'), pk=pk)
    if request.method != 'POST':
        return redirect(f'/online-exams/{exam.pk}/edit/?tab=json')
    from school.access_control import request_has_permission
    if not request_has_permission(request, 'ai.use'):
        messages.error(request, 'Your role does not include AI drafting.')
        return redirect(f'/online-exams/{exam.pk}/edit/')
    try:
        data, _raw = draft_questions(subject=exam.subject.name, class_name=exam.class_level.name,
                                     topic=request.POST.get('topic') or exam.learning_outcome or exam.title,
                                     count=request.POST.get('count', 5) or 5, kinds=request.POST.get('kinds', 'SINGLE'))
        AIDraftLog.objects.create(user=request.user, purpose='exam_questions', prompt=request.POST.get('topic', ''),
                                  response=json.dumps(data), success=True, provider='configured')
        request.session[f'ai_draft_{exam.pk}'] = json.dumps(data, indent=2)
        messages.success(request, f'Drafted {len(data["questions"])} question(s). Review them below, then import.')
    except AIError as exc:
        messages.error(request, str(exc))
    return redirect(f'/online-exams/{exam.pk}/edit/?tab=json&draft=1')
