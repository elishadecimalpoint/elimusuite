from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Sum, Q
from django.http import HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from .models import (AcademicYear, Term, ClassLevel, Stream, Subject, Student, StaffMember,
                     Examination, Mark, PaperMark, SubjectPaper, GradeBand, AttendanceRecord, Lesson, Guardian,
                     Announcement, Payment, FeeCharge, PaymentAllocation, SMSMessage, AuditEvent)
from .portal_services import send_sms
from analytics.models import SubjectAllocation


def staff_required(view):
    return user_passes_test(lambda u: u.is_authenticated and (u.is_staff or u.is_superuser), login_url='login')(view)

@login_required
@staff_required
def assessment_home(request):
    """Assessments (day-to-day): pick an assessment to enter marks or see results. Setting up exams is under Manage exams."""
    exams = Examination.objects.select_related('academic_year', 'term', 'class_level').annotate(mark_count=Count('marks')).order_by('-academic_year__start_date', '-date', 'name')
    q = (request.GET.get('q') or '').strip()
    if q:
        exams = exams.filter(Q(name__icontains=q) | Q(class_level__name__icontains=q))
    teacher = StaffMember.objects.filter(user=request.user).first()
    allocations = list(SubjectAllocation.objects.filter(Q(teacher=teacher) | Q(co_teachers=teacher))
                       .select_related('stream__class_level', 'subject').distinct()) if teacher else []
    my_exams = list(Examination.objects.filter(class_level__in=[a.stream.class_level_id for a in allocations])
                    .select_related('academic_year', 'term', 'class_level').order_by('-academic_year__start_date', '-date', '-pk'))
    selected = next((e for e in my_exams if str(e.pk) == request.GET.get('exam')), my_exams[0] if my_exams else None)
    class_rows = []
    for a in allocations:
        if selected and a.stream.class_level_id == selected.class_level_id:
            learners = Student.objects.filter(status='ACTIVE', stream=a.stream)
            class_rows.append({'stream': a.stream, 'subject': a.subject, 'total': learners.count(),
                               'entered': Mark.objects.filter(examination=selected, subject=a.subject, student__in=learners).count()})
    everything = Examination.objects.annotate(mark_count=Count('marks'))
    stats = [('Assessments', everything.count()), ('With marks', everything.filter(mark_count__gt=0).count()),
             ('Awaiting marks', everything.filter(mark_count=0).count()), ('My classes', len(allocations))]
    return render(request, 'school/assessment_home.html', {
        'examinations': exams, 'q': q, 'stats': stats, 'my_exams': my_exams, 'selected': selected, 'class_rows': class_rows})


@login_required
@staff_required
def examination_list(request):
    exams = Examination.objects.select_related('academic_year','term','class_level').annotate(mark_count=Count('marks')).order_by('-academic_year__start_date','-date','name')
    years = list(AcademicYear.objects.filter(pk__in=Examination.objects.values('academic_year')).order_by('-start_date'))
    year = next((y for y in years if str(y.pk) == request.GET.get('year')), years[0] if years else None)
    exams = list(exams.filter(academic_year=year).order_by('-term__start_date', 'term_id', '-date', 'name')) if year else []
    stats = [('Exams this year', len(exams)), ('With marks', sum(1 for e in exams if e.mark_count)),
             ('Awaiting marks', sum(1 for e in exams if not e.mark_count)), ('Classes examined', len({e.class_level_id for e in exams}))]
    return render(request, 'school/examination_list.html', {'examinations': exams, 'years': years, 'year': year, 'stats': stats})

@login_required
@staff_required
def examination_marks(request, pk):
    exam = get_object_or_404(Examination.objects.select_related('class_level', 'term', 'academic_year'), pk=pk)
    if exam.scoring_mode != 'PAPERS' and request.method == 'GET':
        # Written / project / both entry with Excel upload and X / Y codes
        target = redirect('marks_entry', pk=exam.pk)
        if request.GET:  # keep the learning area and stream that were asked for
            target['Location'] += '?' + request.GET.urlencode()
        return target
    subjects = Subject.objects.filter(Q(class_level=exam.class_level) | Q(class_level__isnull=True)).distinct().order_by('name')
    students = list(Student.objects.filter(status='ACTIVE', class_level=exam.class_level).select_related('stream').order_by('stream__name', 'last_name', 'first_name'))
    selected_subject_id = request.POST.get('subject') or request.GET.get('subject')
    selected_subject = get_object_or_404(subjects, pk=selected_subject_id) if selected_subject_id else subjects.first()
    subject_papers = (
        list(SubjectPaper.objects.filter(subject=selected_subject).order_by('name'))
        if selected_subject and exam.scoring_mode == 'PAPERS' else []
    )
    existing = {m.student_id: m for m in Mark.objects.filter(examination=exam, subject=selected_subject)} if selected_subject else {}
    paper_marks_by_key = {}
    if selected_subject and subject_papers:
        paper_marks_by_key = {
            (mark.student_id, mark.subject_paper_id): mark
            for mark in PaperMark.objects.filter(
                examination=exam, student__in=students, subject_paper__in=subject_papers
            ).select_related('subject_paper')
        }

    if request.method == 'POST':
        if not selected_subject:
            messages.error(request, 'Add a subject to this class before entering marks.')
        elif subject_papers:
            saved_paper_marks = 0
            completed_students = 0
            errors = 0
            teacher = StaffMember.objects.filter(user=request.user).first()
            with transaction.atomic():
                for student in students:
                    posted_scores = {}
                    student_errors = []
                    for paper in subject_papers:
                        raw = request.POST.get(f'paper_{paper.pk}_{student.pk}', '').strip()
                        if raw == '':
                            continue
                        try:
                            score = Decimal(raw)
                        except (InvalidOperation, ValueError):
                            student_errors.append(f'{student.full_name}: invalid score for {paper.name}.')
                            continue
                        if not score.is_finite() or score.as_tuple().exponent < -2:
                            student_errors.append(f'{student.full_name}: use at most two decimal places for {paper.name}.')
                        elif score < 0 or score > paper.maximum_marks:
                            student_errors.append(f'{student.full_name}: {paper.name} must be between 0 and {paper.maximum_marks}.')
                        else:
                            posted_scores[paper.pk] = score
                    if student_errors:
                        errors += len(student_errors)
                        for error in student_errors:
                            messages.error(request, error)
                        continue
                    if not posted_scores:
                        continue
                    for paper in subject_papers:
                        if paper.pk not in posted_scores:
                            continue  # Blank cells leave previously saved paper marks unchanged.
                        PaperMark.objects.update_or_create(
                            examination=exam, student=student, subject_paper=paper,
                            defaults={'score': posted_scores[paper.pk], 'teacher': teacher},
                        )
                        saved_paper_marks += 1

                    saved_for_student = list(PaperMark.objects.filter(
                        examination=exam, student=student, subject_paper__in=subject_papers
                    ).select_related('subject_paper'))
                    if len(saved_for_student) == len(subject_papers):
                        ratio_total = sum((paper.ratio for paper in subject_papers), Decimal('0.00'))
                        weighted_percent_total = sum(
                            ((mark.score * Decimal('100') / Decimal(mark.subject_paper.maximum_marks)) * mark.subject_paper.ratio)
                            for mark in saved_for_student
                        )
                        if ratio_total > 0:
                            weighted_percentage = weighted_percent_total / ratio_total
                            aggregate_score = (weighted_percentage * Decimal(exam.maximum_marks) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                            Mark.objects.update_or_create(
                                examination=exam, student=student, subject=selected_subject,
                                defaults={'score': aggregate_score, 'teacher': teacher,
                                          'remarks': 'Calculated from subject paper ratios'},
                            )
                            completed_students += 1
                    else:
                        # Do not show a stale/legacy subject total while configured papers are only partly marked.
                        Mark.objects.filter(examination=exam, student=student, subject=selected_subject).delete()
            AuditEvent.objects.create(
                user=request.user, action='PAPER_MARKS_ENTRY', model_name='Examination',
                object_reference=str(exam.pk),
                details=f'Saved {saved_paper_marks} paper marks for {selected_subject}; {completed_students} complete subject totals; {errors} validation errors',
            )
            if saved_paper_marks:
                messages.success(request, f'Saved {saved_paper_marks} paper mark(s). {completed_students} student subject total(s) are complete.')
            return redirect(f'/examinations/{exam.pk}/marks/?subject={selected_subject.pk}')
        else:
            saved = 0
            with transaction.atomic():
                for student in students:
                    raw = request.POST.get(f'score_{student.pk}', '').strip()
                    if raw == '':
                        continue
                    try:
                        score = Decimal(raw)
                    except (InvalidOperation, ValueError):
                        messages.error(request, f'Invalid score for {student.full_name}.')
                        continue
                    if not score.is_finite() or score.as_tuple().exponent < -2:
                        messages.error(request, f'{student.full_name}: enter a finite score with no more than two decimal places.')
                        continue
                    from analytics.components import out_of
                    subject_max = out_of(exam, selected_subject)[0]
                    if score < 0 or score > subject_max:
                        messages.error(request, f'{student.full_name}: score must be between 0 and {subject_max}.')
                        continue
                    stored = (score * Decimal(exam.maximum_marks) / Decimal(subject_max)).quantize(Decimal('0.01')) if subject_max != exam.maximum_marks else score
                    Mark.objects.update_or_create(examination=exam, student=student, subject=selected_subject,
                        defaults={'score': stored, 'teacher': StaffMember.objects.filter(user=request.user).first(),
                                  'remarks': f'{score:g}/{subject_max}' if subject_max != exam.maximum_marks else ''})
                    saved += 1
            AuditEvent.objects.create(user=request.user, action='MARKS_ENTRY', model_name='Examination', object_reference=str(exam.pk), details=f'Saved {saved} marks for {selected_subject}')
            if saved:
                messages.success(request, f'Saved marks for {saved} student(s).')
            return redirect(f'/examinations/{exam.pk}/marks/?subject={selected_subject.pk}')

    rows = []
    for student in students:
        rows.append({
            'student': student,
            'mark': existing.get(student.pk),
            'paper_cells': [
                {'paper': paper, 'mark': paper_marks_by_key.get((student.pk, paper.pk))}
                for paper in subject_papers
            ],
        })
    return render(request, 'school/examination_marks.html', {
        'exam': exam, 'subjects': subjects, 'selected_subject': selected_subject,
        'subject_papers': subject_papers, 'rows': rows,
    })

@login_required
@staff_required
def attendance_register(request):
    classes = ClassLevel.objects.order_by('name')
    selected_class = request.POST.get('class_id') or request.GET.get('class') or ''
    date_value = request.POST.get('date') or request.GET.get('date') or str(timezone.localdate())
    selected_date = parse_date(date_value) or timezone.localdate()

    students = Student.objects.filter(status='ACTIVE').select_related(
        'class_level', 'stream'
    ).order_by('class_level__name', 'stream__name', 'last_name', 'first_name')
    if selected_class:
        try:
            selected_class = str(int(selected_class))
            students = students.filter(class_level_id=selected_class)
        except (TypeError, ValueError):
            selected_class = ''

    # Limit each page to 50 students so large schools do not render thousands of form rows.
    page_obj = Paginator(students, 50).get_page(
        request.POST.get('page') or request.GET.get('page')
    )
    page_students = list(page_obj.object_list)
    existing = {
        record.student_id: record
        for record in AttendanceRecord.objects.filter(
            date=selected_date, student_id__in=[student.pk for student in page_students]
        )
    }

    if request.method == 'POST':
        allowed = {choice[0] for choice in AttendanceRecord._meta.get_field('status').choices}
        saved = 0
        with transaction.atomic():
            for student in page_students:
                status = request.POST.get(f'status_{student.pk}', '').strip()
                reason = request.POST.get(f'reason_{student.pk}', '').strip()[:255]
                if status not in allowed:
                    continue
                AttendanceRecord.objects.update_or_create(
                    student=student,
                    date=selected_date,
                    defaults={'status': status, 'reason': reason, 'recorded_by': request.user},
                )
                saved += 1
        AuditEvent.objects.create(
            user=request.user,
            action='ATTENDANCE_MARKED',
            model_name='AttendanceRecord',
            object_reference=str(selected_date),
            details=f'Marked {saved} students on page {page_obj.number}',
        )
        messages.success(request, f'Attendance saved for {saved} student(s) on {selected_date}.')
        return redirect(
            f'/attendance/?class={selected_class}&date={selected_date}&page={page_obj.number}'
        )

    rows = [{'student': student, 'record': existing.get(student.pk)} for student in page_students]
    return render(request, 'school/attendance_register.html', {
        'classes': classes,
        'selected_class': selected_class,
        'selected_date': selected_date,
        'rows': rows,
        'statuses': AttendanceRecord._meta.get_field('status').choices,
        'page_obj': page_obj,
    })

@login_required
@staff_required
def attendance_report(request):
    start = parse_date(request.GET.get('start','')) or timezone.localdate().replace(day=1)
    end = parse_date(request.GET.get('end','')) or timezone.localdate()
    records = AttendanceRecord.objects.filter(date__range=(start,end)).select_related('student','student__class_level').order_by('-date','student__class_level__name','student__last_name')
    class_id = request.GET.get('class', '').strip()
    if class_id:
        try:
            class_id = str(int(class_id))
            records = records.filter(student__class_level_id=class_id)
        except (TypeError, ValueError):
            class_id = ''
    summary = records.values('status').annotate(total=Count('id')).order_by('status')
    if request.GET.get('format') == 'csv':
        import csv
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="attendance_report.csv"'
        writer = csv.writer(response)
        writer.writerow(['Date', 'Admission number', 'Student', 'Class / grade', 'Stream', 'Status', 'Reason', 'Recorded by'])
        for item in records.iterator():
            writer.writerow([item.date, item.student.admission_number, item.student.full_name, item.student.class_level.name, item.student.stream.name if item.student.stream else '', item.get_status_display(), item.reason, item.recorded_by.get_username() if item.recorded_by else ''])
        return response
    return render(request,'school/attendance_report.html',{'records':records[:1000],'summary':summary,'classes':ClassLevel.objects.order_by('name'),'selected_class':class_id or '','start':start,'end':end})

@login_required
@staff_required
def timetable(request):
    lessons = Lesson.objects.select_related('class_level','stream','subject','teacher').order_by('day','start_time','class_level__name')
    class_id = request.GET.get('class', '').strip()
    if class_id:
        try:
            class_id = str(int(class_id))
            lessons = lessons.filter(class_level_id=class_id)
        except (TypeError, ValueError):
            class_id = ''
    return render(request,'school/timetable.html',{'lessons':lessons,'classes':ClassLevel.objects.order_by('name'),'selected_class':class_id or ''})

@login_required
def portal_home(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    student = Student.objects.filter(user=request.user).first()
    if guardian:
        students = guardian.students.select_related('class_level','stream').filter(status='ACTIVE')
    elif student:
        students = Student.objects.filter(pk=student.pk).select_related('class_level','stream')
    elif request.user.is_staff or request.user.is_superuser:
        return redirect('dashboard')
    else:
        return render(request,'school/portal_unlinked.html')
    return render(request,'school/portal_home.html',{'portal_guardian':guardian,'portal_students':students,'announcements':Announcement.objects.filter(audience__in=['ALL','PARENTS' if guardian else 'STUDENTS'],publish_from__lte=timezone.now()).filter(Q(publish_until__isnull=True) | Q(publish_until__gte=timezone.now())).order_by('-publish_from')[:10]})

@login_required
def portal_student_detail(request, pk):
    guardian = Guardian.objects.filter(user=request.user).first()
    own_student = Student.objects.filter(user=request.user).first()
    student = get_object_or_404(Student.objects.select_related('class_level','stream'),pk=pk)
    if not ((guardian and guardian.students.filter(pk=student.pk).exists()) or (own_student and own_student.pk == student.pk)):
        return HttpResponseForbidden('You are not authorised to view this student record.')
    marks = Mark.objects.filter(student=student).select_related('examination','subject','examination__term').order_by('-examination__date','subject__name')
    attendance = AttendanceRecord.objects.filter(student=student).order_by('-date')[:30]
    from .funds import account
    acc = account(student)
    charges, allocations = acc['fees']['charged'], acc['fees']['paid']
    payments = Payment.objects.filter(student=student,status='ACTIVE').order_by('-payment_date')[:20]
    return render(request,'school/portal_student_detail.html',{'student':student,'marks':marks,'attendance':attendance,'charges':charges,'allocations':allocations,'balance':charges-allocations,'transport_balance':acc['transport']['balance'],'others_balance':acc['others']['balance'],'payments':payments})

@login_required
@staff_required
def sms_compose(request):
    recent = SMSMessage.objects.select_related('sent_by').order_by('-created_at')[:30]
    guardians = Guardian.objects.order_by('full_name')
    if request.method == 'POST':
        message = request.POST.get('message','').strip()
        recipient = request.POST.get('recipient','').strip()
        guardian_id = request.POST.get('guardian_id','').strip()
        if guardian_id:
            guardian = get_object_or_404(Guardian,pk=guardian_id)
            recipient = guardian.phone.strip()
        if not recipient or not message:
            messages.error(request,'Enter a recipient phone number and message.')
        elif len(message) > 1600:
            messages.error(request,'Message is too long (maximum 1,600 characters).')
        else:
            record = send_sms(recipient=recipient,message=message,user=request.user)
            AuditEvent.objects.create(user=request.user,action='SMS_'+record.status,model_name='SMSMessage',object_reference=str(record.pk),details=f'To {recipient}; {record.status}')
            if record.status == 'SENT': messages.success(request,'SMS provider accepted the message.')
            elif record.status == 'SIMULATED': messages.warning(request,'SMS was NOT sent. Configure Africa’s Talking credentials in the hosting environment.')
            else: messages.error(request,'SMS sending failed. Check the message log and provider configuration.')
            return redirect('sms_compose')
    return render(request,'school/sms_compose.html',{'recent':recent,'guardians':guardians})
