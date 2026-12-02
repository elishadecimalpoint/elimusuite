"""Report card computation, PDF rendering and online-exam marking."""
import io
import random
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from school.models import Mark, AttendanceRecord, Term, Subject, Examination
from .models import (
    ReportCard, ReportRating, LearningAreaComment, ClassTeacher, CORE_COMPETENCIES, CORE_VALUES,
    RUBRIC, RUBRIC_LABELS, level_for_percentage, ExamAttempt, ExamAnswer,
)

TWO = Decimal('0.01')


# ----------------------------------------------------------------- Report cards
def subjects_for(card):
    return Subject.objects.filter(class_level=card.class_level).order_by('name').distinct()


def learning_areas(card):
    """Average percentage and level per learning area from the term's recorded marks."""
    marks = (Mark.objects.filter(student=card.student, examination__term=card.term,
                                 examination__class_level=card.class_level)
             .select_related('examination', 'subject'))
    per_subject = {}
    for m in marks:
        if not m.examination.maximum_marks:
            continue
        pct = Decimal(m.score) / Decimal(m.examination.maximum_marks) * 100
        per_subject.setdefault(m.subject_id, []).append(pct)
    comments = {c.subject_id: c.comment for c in card.area_comments.all()}
    rows = []
    for subject in subjects_for(card):
        values = per_subject.get(subject.pk, [])
        pct = (sum(values) / len(values)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP) if values else None
        level = level_for_percentage(pct) if pct is not None else None
        rows.append({
            'subject_id': subject.pk, 'subject': subject.name, 'assessments': len(values),
            'percentage': str(pct) if pct is not None else None, 'level': level,
            'level_label': RUBRIC_LABELS.get(level, ''), 'comment': comments.get(subject.pk, ''),
        })
    return rows


def attendance_summary(card):
    term = card.term
    records = AttendanceRecord.objects.filter(student=card.student, date__gte=term.start_date, date__lte=term.end_date)
    total = records.count()
    present = records.filter(status__in=['PRESENT', 'LATE']).count()
    pct = round(present / total * 100) if total else 0
    return {'present': present, 'total': total, 'percentage': pct}


def next_term(term):
    return (Term.objects.filter(start_date__gt=term.end_date).order_by('start_date').first())


def class_teacher_for(card):
    if not card.stream_id:
        return None
    ct = ClassTeacher.objects.filter(stream_id=card.stream_id).select_related('teacher').first()
    return ct.teacher if ct else None


def build_context(card):
    """Everything needed to render a card. Published cards use the frozen snapshot."""
    if card.status == 'PUBLISHED' and card.snapshot:
        return card.snapshot
    competencies = card.ratings_for('COMPETENCY')
    values = card.ratings_for('VALUE')
    nt = next_term(card.term)
    teacher = class_teacher_for(card)
    return {
        'learning_areas': learning_areas(card),
        'competencies': [{'code': c, 'label': l, 'level': competencies.get(c)} for c, l in CORE_COMPETENCIES],
        'values': [{'code': c, 'label': l, 'level': values.get(c)} for c, l in CORE_VALUES],
        'attendance': attendance_summary(card),
        'next_term_opens': nt.start_date.isoformat() if nt else None,
        'class_teacher': teacher.full_name if teacher else '',
        'class_teacher_remark': card.class_teacher_remark,
        'head_teacher_remark': card.head_teacher_remark,
        'student_name': card.student.full_name,
        'admission_number': card.student.admission_number,
        'class_name': f'{card.class_level.name} {card.stream.name}' if card.stream_id else card.class_level.name,
        'term_name': f'{card.term.name}, {card.term.academic_year.name}',
    }


def missing_items(card, ctx=None):
    ctx = ctx or build_context(card)
    missing = []
    if not any(a['assessments'] for a in ctx['learning_areas']):
        missing.append('No assessments this term')
    elif any(a['assessments'] == 0 for a in ctx['learning_areas']):
        missing.append('Some learning areas have no marks')
    if any(not c['level'] for c in ctx['competencies']):
        missing.append('Core competencies not all rated')
    if any(not v['level'] for v in ctx['values']):
        missing.append('Values not all rated')
    if not card.class_teacher_remark.strip():
        missing.append("Class teacher's remark")
    return missing


@transaction.atomic
def generate_cards(term, class_level, stream=None):
    from school.models import Student
    students = Student.objects.filter(class_level=class_level, status='ACTIVE')
    if stream:
        students = students.filter(stream=stream)
    created = 0
    for s in students:
        _card, made = ReportCard.objects.get_or_create(
            student=s, term=term, defaults={'class_level': class_level, 'stream': s.stream})
        created += int(made)
    return created, students.count()


def save_ratings(card, kind, data):
    items = CORE_COMPETENCIES if kind == 'COMPETENCY' else CORE_VALUES
    valid_levels = {code for code, *_ in RUBRIC}
    for code, _label in items:
        level = (data.get(f'{kind.lower()}_{code}') or '').strip()
        if level in valid_levels:
            ReportRating.objects.update_or_create(report=card, kind=kind, item=code, defaults={'level': level})
        elif level == '':
            ReportRating.objects.filter(report=card, kind=kind, item=code).delete()


def save_area_comments(card, data):
    for subject in subjects_for(card):
        text = (data.get(f'area_{subject.pk}') or '').strip()[:255]
        LearningAreaComment.objects.update_or_create(report=card, subject=subject, defaults={'comment': text})


@transaction.atomic
def publish(card, user):
    card.snapshot = build_context(card)
    card.status = 'PUBLISHED'
    card.published_by = user
    card.published_at = timezone.now()
    card.save()


# ------------------------------------------------------------------ PDF
def render_pdf(card, school, verify_url):
    """Render an A4 report card (2 pages) with letterhead, QR verification and watermark."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                    TableStyle, PageBreak, Image, KeepTogether)
    import qrcode

    ctx = build_context(card)
    draft = card.status != 'PUBLISHED'
    buf = io.BytesIO()
    green = colors.HexColor('#1f7a4d')
    grey = colors.HexColor('#6b7280')
    base = ParagraphStyle('b', fontName='Helvetica', fontSize=8.5, leading=11)
    small = ParagraphStyle('s', parent=base, fontSize=7, textColor=grey, leading=9)
    h1 = ParagraphStyle('h1', parent=base, fontName='Times-Bold', fontSize=17, leading=20, alignment=1)
    h2 = ParagraphStyle('h2', parent=base, fontName='Times-Bold', fontSize=11, leading=14, spaceBefore=6, spaceAfter=3)
    center_small = ParagraphStyle('cs', parent=small, alignment=1)
    ref = card.reference if card.pk else 'RC-DRAFT'

    def decorate(canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(grey)
        canvas.drawString(18 * mm, 10 * mm, f'Ref {ref}  ·  Document {"DRAFT" if draft else card.verification_code}')
        canvas.drawRightString(w - 18 * mm, 10 * mm, f'Page {doc.page}')
        if doc.page > 1:
            canvas.setFont('Times-Bold', 9)
            canvas.setFillColor(colors.black)
            canvas.drawString(18 * mm, h - 15 * mm, school.name)
            if getattr(school, 'knec_code', ''):
                canvas.setFont('Helvetica', 7)
                canvas.drawRightString(w - 18 * mm, h - 15 * mm, f'KNEC Code {school.knec_code}')
            canvas.setStrokeColor(green)
            canvas.line(18 * mm, h - 17 * mm, w - 18 * mm, h - 17 * mm)
        if draft:
            canvas.setFont('Helvetica-Bold', 70)
            canvas.setFillColor(colors.Color(0.85, 0.85, 0.85, alpha=0.35))
            canvas.translate(w / 2, h / 2)
            canvas.rotate(40)
            canvas.drawCentredString(0, 0, 'DRAFT')
        canvas.restoreState()

    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm, bottomMargin=18 * mm,
                          title=f'Report card – {ctx["student_name"]}', author=school.name)
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id='f')
    doc.addPageTemplates([PageTemplate(id='p', frames=[frame], onPage=decorate)])
    story = []

    # Letterhead
    logo = None
    if getattr(school, 'logo', None):
        try:
            logo = Image(school.logo.path, width=16 * mm, height=16 * mm)
        except Exception:
            logo = None
    contact = ' · '.join(x for x in [getattr(school, 'county', ''), school.phone, school.email] if x)
    head = [Paragraph(school.name, h1)]
    if school.motto:
        head.append(Paragraph(f'<i>{school.motto}</i>', center_small))
    head.append(Paragraph(contact or school.address or '', center_small))
    story.append(Table([[logo or '', head, '']], colWidths=[20 * mm, doc.width - 40 * mm, 20 * mm],
                       style=[('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    knec = getattr(school, 'knec_code', '')
    story.append(Table([[Paragraph(f'KNEC Code {knec}' if knec else '', small)]], colWidths=[doc.width],
                       style=[('LINEBELOW', (0, 0), (-1, -1), 1, green)]))
    story.append(Spacer(1, 4 * mm))

    # Title + QR box
    qr_img = qrcode.make(verify_url, box_size=3, border=1)
    qbuf = io.BytesIO()
    qr_img.save(qbuf, format='PNG')
    qbuf.seek(0)
    qr = Image(qbuf, width=18 * mm, height=18 * mm)
    verify_box = Table([[qr, Paragraph(f'<b>Verify this document</b><br/>Scan the code or visit<br/>{verify_url}<br/>Code <b>{"DRAFT" if draft else card.verification_code}</b>', small)]],
                       colWidths=[20 * mm, 42 * mm], style=[('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#d1d5db')), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')])
    title = [Paragraph("<b>Learner's report card</b>", ParagraphStyle('t', parent=base, fontName='Times-Bold', fontSize=12, leading=15)),
             Paragraph(ctx['term_name'], small)]
    story.append(Table([[title, verify_box]], colWidths=[doc.width - 64 * mm, 64 * mm], style=[('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(Spacer(1, 3 * mm))
    details = [['Learner', ctx['student_name']], ['Admission no.', ctx['admission_number']],
               ['Class', ctx['class_name']], ['Class teacher', ctx['class_teacher'] or '—']]
    story.append(Table([[Paragraph(a, small), Paragraph(f'<b>{b}</b>', base)] for a, b in details], colWidths=[28 * mm, 80 * mm],
                       style=[('BOTTOMPADDING', (0, 0), (-1, -1), 1), ('TOPPADDING', (0, 0), (-1, -1), 1), ('LEFTPADDING', (0, 0), (-1, -1), 0)], hAlign='LEFT'))

    line_style = [('LINEBELOW', (0, 0), (-1, 0), 0.8, colors.black), ('FONT', (0, 0), (-1, 0), 'Helvetica-Bold', 7.5),
                  ('FONT', (0, 1), (-1, -1), 'Helvetica', 8), ('LINEBELOW', (0, 1), (-1, -1), 0.25, colors.HexColor('#e5e7eb')),
                  ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    story.append(Paragraph('Learning areas', h2))
    rows = [['Learning area', 'Score %', 'Level', "Teacher's comment"]]
    for a in ctx['learning_areas']:
        rows.append([Paragraph(a['subject'], base), a['percentage'] or '–', a['level'] or '–', Paragraph(a['comment'] or '', base)])
    if len(rows) == 1:
        rows.append(['No learning areas assigned to this class', '', '', ''])
    story.append(Table(rows, colWidths=[52 * mm, 18 * mm, 16 * mm, doc.width - 86 * mm], style=line_style, repeatRows=1))

    story.append(Spacer(1, 2 * mm))
    comp_rows = [['Core competencies', 'Level']] + [[c['label'], c['level'] or '–'] for c in ctx['competencies']]
    val_rows = [['Values', 'Level']] + [[v['label'], v['level'] or '–'] for v in ctx['values']]
    half = doc.width / 2 - 3 * mm
    story.append(Table([[Table(comp_rows, colWidths=[half - 14 * mm, 14 * mm], style=line_style),
                         Table(val_rows, colWidths=[half - 14 * mm, 14 * mm], style=line_style)]],
                       colWidths=[half + 3 * mm, half + 3 * mm], style=[('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    story.append(Spacer(1, 2 * mm))
    story.append(Paragraph('Key: ' + ' · '.join(f'{c} {l}' for c, l, _p, _m in RUBRIC), small))
    story.append(Spacer(1, 4 * mm))
    att = ctx['attendance']
    nt = ctx['next_term_opens']
    if nt:
        from datetime import date
        nt = date.fromisoformat(nt).strftime('%A %d %B %Y')
    story.append(Table([['Attendance', f'{att["present"]} of {att["total"]} days ({att["percentage"]}%)'],
                        ['Next term opens', nt or 'To be communicated']], colWidths=[30 * mm, 100 * mm],
                       style=[('FONT', (0, 0), (0, -1), 'Helvetica', 7.5), ('TEXTCOLOR', (0, 0), (0, -1), grey), ('FONT', (1, 0), (1, -1), 'Helvetica', 8), ('LEFTPADDING', (0, 0), (-1, -1), 0)], hAlign='LEFT'))

    # Page 2: remarks and signatures
    story.append(PageBreak())
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph("Class teacher's remarks", h2))
    story.append(Paragraph(ctx['class_teacher_remark'] or '&nbsp;', base))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Head teacher's remarks", h2))
    story.append(Paragraph(ctx['head_teacher_remark'] or '&nbsp;', base))
    story.append(Spacer(1, 22 * mm))
    head_name = getattr(school, 'head_teacher_name', '') or ''
    sig = lambda name, role: [Paragraph(f'{name}<br/>{role}<br/>Date: ____________________', small)]
    story.append(KeepTogether(Table(
        [[sig(ctx['class_teacher'], 'Class teacher'), '', sig(head_name, 'Head teacher')],
         ['', '', ''], [sig('', 'Parent or guardian'), '', '']],
        colWidths=[doc.width * 0.42, doc.width * 0.16, doc.width * 0.42], rowHeights=[None, 18 * mm, None],
        style=[('LINEABOVE', (0, 0), (0, 0), 0.6, colors.black), ('LINEABOVE', (2, 0), (2, 0), 0.6, colors.black),
               ('LINEABOVE', (0, 2), (0, 2), 0.6, colors.black)])))
    doc.build(story)
    return buf.getvalue()


# ------------------------------------------------------------------ Online exams
def start_attempt(exam, student):
    order = list(exam.questions.values_list('pk', flat=True))
    if exam.shuffle_questions:
        random.shuffle(order)
    return ExamAttempt.objects.create(exam=exam, student=student, question_order=order, max_score=exam.total_marks)


def parse_response(question, raw_values):
    """Convert POSTed values into the stored response shape."""
    if question.kind == 'MULTI':
        out = []
        for v in raw_values:
            try:
                out.append(int(v))
            except (TypeError, ValueError):
                pass
        return sorted(set(out))
    value = raw_values[0] if raw_values else None
    if value in (None, ''):
        return None
    if question.kind in ('SINGLE', 'TRUE_FALSE'):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return str(value)[:5000]


def save_answers(attempt, post_data):
    """Store answers for questions shown on the submitted page (marked with seen_<id>)."""
    for q in attempt.exam.questions.all():
        if f'seen_{q.pk}' not in post_data and f'q_{q.pk}' not in post_data:
            continue
        response = parse_response(q, post_data.getlist(f'q_{q.pk}'))
        ExamAnswer.objects.update_or_create(attempt=attempt, question=q, defaults={'response': response, 'awarded': q.mark(response)})


@transaction.atomic
def submit_attempt(attempt, post_data, auto=False):
    """Record answers, auto-mark what can be auto-marked, and close the attempt."""
    attempt = ExamAttempt.objects.select_for_update().get(pk=attempt.pk)
    if attempt.status != 'IN_PROGRESS':
        return attempt
    save_answers(attempt, post_data)
    for q in attempt.exam.questions.all():
        ExamAnswer.objects.get_or_create(attempt=attempt, question=q, defaults={'response': None, 'awarded': q.mark(None)})
    attempt.submitted_at = timezone.now()
    attempt.auto_submitted = auto
    attempt.status = 'SUBMITTED'
    attempt.save(update_fields=['submitted_at', 'auto_submitted', 'status', 'updated_at'])
    attempt.recalculate()
    if attempt.status == 'MARKED':
        sync_to_marks(attempt)
    return attempt


def sync_to_marks(attempt):
    """Copy the best non-practice score into the linked assessment, if configured."""
    exam = attempt.exam
    if exam.is_practice or not exam.linked_examination_id or attempt.status != 'MARKED' or not attempt.max_score:
        return None
    target = exam.linked_examination
    scaled = (attempt.score / attempt.max_score * Decimal(target.maximum_marks)).quantize(TWO, rounding=ROUND_HALF_UP)
    mark, _ = Mark.objects.update_or_create(examination=target, student=attempt.student, subject=exam.subject,
                                            defaults={'score': scaled, 'remarks': f'Online exam: {exam.title}'[:255]})
    return mark


def expire_overdue(exam=None):
    """Auto-submit attempts whose timer has run out (called lazily on page loads)."""
    qs = ExamAttempt.objects.filter(status='IN_PROGRESS').select_related('exam')
    if exam:
        qs = qs.filter(exam=exam)
    from django.http import QueryDict
    for att in qs:
        if att.seconds_left <= 0:
            submit_attempt(att, QueryDict(''), auto=True)
