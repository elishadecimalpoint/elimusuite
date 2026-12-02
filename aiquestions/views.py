from decimal import Decimal
from io import BytesIO

from django.contrib import messages
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render

from school.access_control import permission_required
from school.cbc import sort_key
from school.models import ClassLevel, Subject, Term
from resources.models import Collection, ResourceFile
from .extract import index_file
from .generator import candidate_files, retrieve, ai_generate, offline_generate, level_code, KINDS
from .models import QuestionSet, SourceText

KIND_LABELS = [('SINGLE', 'Multiple choice'), ('MULTI', 'Multiple answers'), ('TRUE_FALSE', 'True / false'), ('SHORT', 'Short answer / fill in'),
               ('NUMBER', 'Numeric'), ('ESSAY', 'Structured / open-ended')]


def _ai_on():
    from academics.ai import ai_configured
    return ai_configured()


@permission_required('aiquestions.use')
def home(request):
    levels = sorted(ClassLevel.objects.all(), key=lambda c: sort_key(c.name))
    src = request.POST if request.method == 'POST' else request.GET
    level = ClassLevel.objects.filter(pk=src.get('level') or 0).first()
    subject = Subject.objects.filter(pk=src.get('subject') or 0).first()
    topic = (src.get('topic') or '').strip()[:255]
    ctx = {'levels': levels, 'subjects': Subject.objects.order_by('name'), 'level': level, 'subject': subject, 'topic': topic,
           'kind_labels': KIND_LABELS, 'ai_on': _ai_on(), 'sets': QuestionSet.objects.select_related('subject', 'class_level')[:15], 'src': src,
           'chosen_kinds': src.getlist('kinds') or ['SINGLE', 'SHORT', 'ESSAY']}
    if level and subject:
        files = candidate_files(request, level, subject)
        ctx['files'] = files
        ctx['indexed'] = {st.rfile_id: st for st in SourceText.objects.filter(rfile__in=files)}
        try:
            from academics.models import Strand
            ctx['strands'] = Strand.objects.filter(subject=subject, class_level=level).prefetch_related('sub_strands')
        except Exception:
            pass
    if request.method == 'POST' and request.POST.get('action') == 'generate':
        return _generate(request, ctx)
    return render(request, 'aiquestions/home.html', ctx)


def _generate(request, ctx):
    level, subject, topic = ctx['level'], ctx['subject'], ctx['topic']
    if not (level and subject and topic):
        messages.error(request, 'Choose the class, the learning area and the strand / topic.')
        return render(request, 'aiquestions/home.html', ctx)
    chosen = [f for f in ctx.get('files', []) if str(f.pk) in request.POST.getlist('files')] or ctx.get('files', [])
    if not chosen:
        messages.error(request, f'No curriculum design or notes for {subject.name} {level.name} in the resource library yet. Upload one below.')
        return render(request, 'aiquestions/home.html', ctx)
    excerpts = retrieve(chosen, f'{topic} {subject.name}')
    if not excerpts:
        messages.error(request, 'Nothing in the chosen documents matches that topic. Check the spelling or choose other documents.')
        return render(request, 'aiquestions/home.html', ctx)
    try:
        count = max(1, min(int(request.POST.get('count') or 10), 40))
    except ValueError:
        count = 10
    kinds = [k for k in request.POST.getlist('kinds') if k in KINDS] or ['SINGLE', 'SHORT', 'ESSAY']
    difficulty = request.POST.get('difficulty') if request.POST.get('difficulty') in ('easy', 'medium', 'hard', 'mixed') else 'medium'
    notes, provider = '', 'ai'
    if ctx['ai_on'] and request.POST.get('engine') != 'offline':
        try:
            questions, gap = ai_generate(excerpts, subject=subject.name, class_name=level.name, topic=topic, count=count, kinds=kinds, difficulty=difficulty)
            notes = gap
        except Exception as exc:
            questions, provider = offline_generate(excerpts, count=count, kinds=kinds), 'offline'
            notes = f'AI service unavailable ({exc}); used the offline generator instead.'
    else:
        questions, provider = offline_generate(excerpts, count=count, kinds=kinds), 'offline'
        if not ctx['ai_on']:
            notes = 'AI is not configured on this server, so the offline generator built these from the documents (fill-in, true/false, multiple choice from definitions, and open questions from the learning outcomes). Add AI_API_KEY for richer questions.'
    if not questions:
        messages.warning(request, notes or 'No questions could be built from these excerpts. Try a broader topic or other documents.')
        return render(request, 'aiquestions/home.html', ctx)
    with transaction.atomic():
        qs = QuestionSet.objects.create(title=f'{subject.name} {level.name}: {topic}'[:160], subject=subject, class_level=level, topic=topic,
                                        kinds=kinds, difficulty=difficulty, provider=provider, questions=questions, excerpts=excerpts, notes=notes,
                                        created_by=request.user)
        qs.sources.set({e['file_id'] for e in excerpts})
    messages.success(request, f'{len(questions)} questions generated from {len({e["file_id"] for e in excerpts})} document(s). Review them before use.')
    return redirect('aiq_set', pk=qs.pk)


@permission_required('aiquestions.use')
def upload(request):
    """Upload a curriculum design or notes into the school's own (private) library collection."""
    if request.method != 'POST' or not request.FILES.get('file'):
        messages.error(request, 'Choose a file to upload.')
        return redirect('aiq_home')
    f = request.FILES['file']
    if not f.name.lower().endswith(('.pdf', '.docx', '.txt', '.pptx')):
        messages.error(request, 'Upload a PDF, Word (.docx), PowerPoint (.pptx) or text file.')
        return redirect('aiq_home')
    level = ClassLevel.objects.filter(pk=request.POST.get('level') or 0).first()
    subject = Subject.objects.filter(pk=request.POST.get('subject') or 0).first()
    rtype = 'CURRICULUM' if request.POST.get('rtype') != 'NOTES' else 'NOTES'
    code = level_code(level) or 'ALL'
    school = request.current_school
    col, _ = Collection.objects.get_or_create(school=school, rtype=rtype, level=code, subject=subject.name if subject else '',
                                              defaults={'title': f"{school.name} — {'Curriculum designs' if rtype == 'CURRICULUM' else 'Notes'} {level.name if level else ''} {subject.name if subject else ''}".strip(),
                                                        'access': 'MEMBERS', 'created_by': request.user})
    rf = ResourceFile.objects.create(collection=col, title=(request.POST.get('title') or f.name.rsplit('.', 1)[0])[:200],
                                     subject=subject.name if subject else '', kind='NOTES', file=f, size=f.size)
    st = index_file(rf, force=True)
    if st.status == 'OK':
        messages.success(request, f'"{rf.title}" uploaded to your school library and read ({st.pages} page(s)). It is now used for questions.')
    else:
        messages.warning(request, f'"{rf.title}" uploaded, but no text could be read: {st.error}')
    return redirect(f"/ai-questions/?level={level.pk if level else ''}&subject={subject.pk if subject else ''}")


@permission_required('aiquestions.use')
def set_detail(request, pk):
    qs = get_object_or_404(QuestionSet, pk=pk)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'remove':
            i = int(request.POST.get('i', -1))
            if 0 <= i < len(qs.questions):
                q = list(qs.questions)
                q.pop(i)
                qs.questions = q
                qs.save(update_fields=['questions', 'updated_at'])
        elif action == 'edit':
            i = int(request.POST.get('i', -1))
            if 0 <= i < len(qs.questions):
                q = list(qs.questions)
                q[i]['text'] = (request.POST.get('text') or q[i]['text']).strip()
                q[i]['explanation'] = (request.POST.get('explanation') or '').strip()
                try:
                    q[i]['marks'] = max(0.5, float(request.POST.get('marks') or q[i]['marks']))
                except ValueError:
                    pass
                qs.questions = q
                qs.save(update_fields=['questions', 'updated_at'])
                messages.success(request, f'Question {i + 1} updated.')
        elif action == 'import':
            return _import(request, qs)
        return redirect('aiq_set', pk=qs.pk)
    ex = {e['n']: e for e in qs.excerpts}
    rows = [{'i': i, 'q': q, 'sources': [ex[n] for n in q.get('source', []) if n in ex],
             'answer': _answer(q)} for i, q in enumerate(qs.questions)]
    from academics.models import OnlineExam
    exams = OnlineExam.objects.filter(subject=qs.subject, class_level=qs.class_level, status='DRAFT')
    return render(request, 'aiquestions/set.html', {'qs': qs, 'rows': rows, 'exams': exams})


def _answer(q):
    if q['type'] in ('SINGLE', 'MULTI', 'TRUE_FALSE'):
        return ', '.join(q['options'][i] for i in q['correct'] if i < len(q['options']))
    if q['type'] in ('SHORT', 'NUMBER'):
        return ' / '.join(str(x) for x in q['correct'])
    return ''


def _import(request, qs):
    from academics.models import OnlineExam, Question
    exam = OnlineExam.objects.filter(pk=request.POST.get('exam') or 0, status='DRAFT').first()
    if not exam:
        exam = OnlineExam.objects.create(title=qs.title[:160], class_level=qs.class_level, subject=qs.subject, learning_outcome=qs.topic[:255],
                                         term=Term.objects.filter(is_current=True).first(), created_by=request.user,
                                         instructions='Answer all the questions.')
    start = exam.questions.count()
    for i, q in enumerate(qs.questions, start=1):
        Question.objects.create(exam=exam, order=start + i, kind=q['type'], text=q['text'], options=q['options'], correct=q['correct'],
                                marks=Decimal(str(q.get('marks') or 1)), explanation=q.get('explanation', ''))
    qs.imported_exam = exam
    qs.save(update_fields=['imported_exam', 'updated_at'])
    messages.success(request, f'{len(qs.questions)} questions added to the online exam "{exam.title}" (draft). Check it, then open it to learners.')
    return redirect('exam_edit', pk=exam.pk)


@permission_required('aiquestions.use')
def set_pdf(request, pk):
    qs = get_object_or_404(QuestionSet, pk=pk)
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
    from xml.sax.saxutils import escape
    ss = getSampleStyleSheet()
    body = ParagraphStyle('b', parent=ss['Normal'], fontSize=10.5, leading=14)
    small = ParagraphStyle('s', parent=ss['Normal'], fontSize=8.5, leading=11, textColor=colors.HexColor('#475467'))
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm, title=qs.title)
    school = request.current_school
    head = [Paragraph(escape(school.name), ss['Title']), Paragraph(f'<b>{escape(qs.subject.name if qs.subject else "")} — {escape(qs.class_level.name if qs.class_level else "")}</b>', body),
            Paragraph(f'Topic: {escape(qs.topic)} · Total: {qs.total_marks:g} marks', body),
            Paragraph('Name: ____________________________ Adm no.: __________ Class: __________', body), Spacer(1, 8)]
    story = list(head)
    letters = 'abcdefgh'
    for i, q in enumerate(qs.questions, 1):
        story.append(Paragraph(f'<b>{i}.</b> {escape(q["text"])} <i>({q.get("marks", 1):g} mark{"s" if float(q.get("marks", 1)) != 1 else ""})</i>', body))
        if q['type'] in ('SINGLE', 'MULTI', 'TRUE_FALSE'):
            for j, o in enumerate(q['options']):
                story.append(Paragraph(f'&nbsp;&nbsp;&nbsp;&nbsp;{letters[j]}) {escape(o)}', body))
        else:
            lines = 6 if q['type'] == 'ESSAY' else 1
            story.append(Paragraph('<br/>'.join(['_' * 95] * lines), small))
        story.append(Spacer(1, 7))
    story += [PageBreak(), Paragraph('MARKING SCHEME', ss['Heading2']), Paragraph(f'{escape(qs.title)}', body), Spacer(1, 6)]
    ex = {e['n']: e for e in qs.excerpts}
    for i, q in enumerate(qs.questions, 1):
        ans = _answer(q)
        story.append(Paragraph(f'<b>{i}.</b> {escape(ans) if ans else ""} {escape(q.get("explanation", ""))}', body))
        refs = '; '.join(f'{ex[n]["title"]}' + (f' p.{ex[n]["page"]}' if ex[n]['page'] else '') for n in q.get('source', []) if n in ex)
        if refs:
            story.append(Paragraph(f'Source: {escape(refs)}' + (f' — “{escape(q.get("basis", ""))}”' if q.get('basis') else ''), small))
        story.append(Spacer(1, 5))
    doc.build(story)
    resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
    resp['Content-Disposition'] = f'inline; filename="questions-{qs.pk}.pdf"'
    return resp
