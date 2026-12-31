"""Authenticated operational views for staff, academics, library and timetables.

These views intentionally use existing models; they do not require new migrations.
"""
from .tenant import get_current_school
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import (
    StaffMember, Book, BookCopy, Loan, LibraryReservation, Lesson,
    Examination, Announcement, AcademicYear, Term, ClassLevel, Subject, SubjectPaper,
    PaperMark, Student, Stream, Mark, GradeBand, AuditEvent, SchoolProfile,
)
from .operations_forms import (
    StaffMemberForm, BookForm, BookCopyForm, LoanIssueForm,
    LibraryReservationForm, LessonForm, ExaminationForm, AnnouncementForm, GradeBandForm,
    AcademicYearForm, TermForm, ClassLevelForm, SubjectForm, SubjectPaperForm,
)

def staff_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not (request.user.is_staff or request.user.is_superuser):
            return HttpResponseForbidden('This page is available to authorised school staff only.')
        return view(request, *args, **kwargs)
    return wrapped


def _audit(request, action, model_name, reference='', details=''):
    AuditEvent.objects.create(
        user=request.user,
        action=action,
        model_name=model_name,
        object_reference=str(reference),
        details=details,
    )


# ------------------------------ Staff --------------------------------------
@staff_required
def staff_list(request):
    records = StaffMember.objects.select_related('user').order_by('active', 'full_name')
    query = request.GET.get('q', '').strip()
    active = request.GET.get('active', 'yes')
    if query:
        records = records.filter(
            Q(full_name__icontains=query) | Q(staff_number__icontains=query) |
            Q(role__icontains=query) | Q(department__icontains=query) |
            Q(phone__icontains=query) | Q(email__icontains=query)
        )
    if active == 'yes':
        records = records.filter(active=True)
    elif active == 'no':
        records = records.filter(active=False)
    page_obj = Paginator(records, 25).get_page(request.GET.get('page'))
    return render(request, 'school/staff_list.html', {
        'staff_members': page_obj.object_list, 'page_obj': page_obj,
        'query': query, 'active_filter': active,
        'active_count': StaffMember.objects.filter(active=True).count(),
        'all_count': StaffMember.objects.count(),
    })


@staff_required
def staff_edit(request, pk=None):
    record = get_object_or_404(StaffMember, pk=pk) if pk is not None else None
    form = StaffMemberForm(request.POST or None, instance=record)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'StaffMember', saved.staff_number, 'Staff profile saved')
        messages.success(request, f'Staff record for {saved.full_name} was saved.')
        return redirect('staff_list')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Edit staff member' if record else 'Register staff member',
        'page_subtitle': 'Maintain teacher and non-teaching staff details.',
        'cancel_url': 'staff_list', 'submit_label': 'Save staff record',
    })


@staff_required
@require_POST
def staff_toggle(request, pk):
    member = get_object_or_404(StaffMember, pk=pk)
    member.active = not member.active
    member.save(update_fields=['active', 'updated_at'])
    _audit(request, 'STATUS_CHANGE', 'StaffMember', member.staff_number, f'active={member.active}')
    messages.success(request, f'{member.full_name} is now {"active" if member.active else "inactive"}.')
    return redirect('staff_list')


# ------------------------------ Library ------------------------------------
@staff_required
def library_home(request):
    books = Book.objects.annotate(
        copy_count=Count('copies', distinct=True),
        available_count=Count('copies', filter=Q(copies__status='AVAILABLE'), distinct=True),
    ).order_by('title')
    query = request.GET.get('q', '').strip()
    if query:
        books = books.filter(Q(title__icontains=query) | Q(author__icontains=query) | Q(isbn__icontains=query) | Q(category__icontains=query))
    page_obj = Paginator(books, 25).get_page(request.GET.get('page'))
    today = timezone.localdate()
    return render(request, 'school/library_home.html', {
        'books': page_obj.object_list, 'page_obj': page_obj, 'query': query,
        'title_count': Book.objects.count(),
        'today': today,
        'copy_count': BookCopy.objects.count(),
        'available_count': BookCopy.objects.filter(status='AVAILABLE').count(),
        'open_loans': Loan.objects.filter(returned_at__isnull=True).count(),
        'overdue_count': Loan.objects.filter(returned_at__isnull=True, due_date__lt=today).count(),
        'recent_loans': Loan.objects.select_related('copy__book', 'student', 'staff').order_by('-issued_at')[:10],
        'copies': BookCopy.objects.select_related('book').order_by('book__title', 'accession_number')[:40],
        'reservations': LibraryReservation.objects.select_related('book', 'student').filter(status='ACTIVE').order_by('reserved_on')[:10],
    })


@staff_required
def book_edit(request, pk=None):
    record = get_object_or_404(Book, pk=pk) if pk is not None else None
    form = BookForm(request.POST or None, instance=record)
    if request.method == 'POST' and form.is_valid():
        book = form.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'Book', book.pk, book.title)
        messages.success(request, f'Book catalogue record for “{book.title}” was saved.')
        return redirect('library_home')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Edit book' if record else 'Add book title',
        'page_subtitle': 'Catalogue information is separate from each physical copy.',
        'cancel_url': 'library_home', 'submit_label': 'Save book',
    })


@staff_required
def book_copy_edit(request, pk=None):
    record = get_object_or_404(BookCopy, pk=pk) if pk is not None else None
    form = BookCopyForm(request.POST or None, instance=record)
    if request.method == 'POST' and form.is_valid():
        copy = form.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'BookCopy', copy.accession_number, f'Copy saved for {copy.book.title}')
        messages.success(request, f'Copy {copy.accession_number} was saved.')
        return redirect('library_home')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Edit library copy' if record else 'Register library copy',
        'page_subtitle': 'Each physical copy must have a unique accession number. Open loans can only be closed through the return workflow.',
        'cancel_url': 'library_home', 'submit_label': 'Save copy',
    })


@staff_required
def loan_issue(request):
    form = LoanIssueForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                copy = BookCopy.objects.select_for_update().get(pk=form.cleaned_data['copy'].pk)
                if copy.status != 'AVAILABLE' or Loan.objects.filter(copy=copy, returned_at__isnull=True).exists():
                    form.add_error('copy', 'This copy has just become unavailable. Refresh the page and select another copy.')
                else:
                    loan = form.save(commit=False)
                    loan.copy = copy
                    loan.save()
                    copy.status = 'BORROWED'
                    copy.save(update_fields=['status', 'updated_at'])
                    reservation = LibraryReservation.objects.filter(book=copy.book, student=loan.student, status='ACTIVE').order_by('reserved_on', 'pk').first() if loan.student_id else None
                    if reservation:
                        reservation.status = 'FULFILLED'
                        reservation.save(update_fields=['status', 'updated_at'])
                        _audit(request, 'LIBRARY_RESERVATION_FULFILLED', 'LibraryReservation', reservation.pk, f'Fulfilled by loan {loan.pk}')
                    _audit(request, 'LIBRARY_ISSUE', 'Loan', loan.pk, f'{copy.accession_number} issued to {loan.borrower_detail}')
                    messages.success(request, f'{copy.book.title} ({copy.accession_number}) was issued to {loan.borrower_name}.')
                    return redirect('library_loans')
        except BookCopy.DoesNotExist:
            form.add_error('copy', 'The selected book copy no longer exists.')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Issue a library book (manual capture)',
        'page_subtitle': 'Choose an available copy and the borrower — a learner or a staff member.',
        'cancel_url': 'library_home', 'submit_label': 'Issue book', 'alt_url': 'library_desk', 'alt_label': '▤ Scan barcode instead',
    })


@staff_required
def library_loans(request):
    loans = Loan.objects.select_related('copy__book', 'student', 'staff').order_by('-issued_at', '-pk')
    state = request.GET.get('state', 'open')
    query = request.GET.get('q', '').strip()
    if state == 'open':
        loans = loans.filter(returned_at__isnull=True)
    elif state == 'returned':
        loans = loans.filter(returned_at__isnull=False)
    elif state == 'overdue':
        loans = loans.filter(returned_at__isnull=True, due_date__lt=timezone.localdate())
    if query:
        loans = loans.filter(Q(student__admission_number__icontains=query) | Q(student__first_name__icontains=query) | Q(student__last_name__icontains=query) | Q(staff__full_name__icontains=query) | Q(copy__book__title__icontains=query) | Q(copy__accession_number__icontains=query))
    page_obj = Paginator(loans, 30).get_page(request.GET.get('page'))
    return render(request, 'school/library_loans.html', {'loans': page_obj.object_list, 'page_obj': page_obj, 'state': state, 'query': query, 'today': timezone.localdate()})


@staff_required
@require_POST
def loan_return(request, pk):
    loan = get_object_or_404(Loan.objects.select_related('copy__book', 'student'), pk=pk)
    if loan.returned_at:
        messages.info(request, 'This loan has already been returned.')
        return redirect('library_loans')
    try:
        fine = Decimal(request.POST.get('fine_amount', '0') or '0')
        if (not fine.is_finite() or fine < 0 or fine > Decimal('9999999.99') or fine.as_tuple().exponent < -2):
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        messages.error(request, 'Fine amount must be zero or a positive amount.')
        return redirect('library_loans')
    with transaction.atomic():
        loan = Loan.objects.select_for_update().select_related('copy').get(pk=loan.pk)
        if loan.returned_at:
            messages.info(request, 'This loan has already been returned.')
            return redirect('library_loans')
        loan.returned_at = timezone.localdate()
        loan.fine_amount = fine
        loan.save(update_fields=['returned_at', 'fine_amount', 'updated_at'])
        copy = BookCopy.objects.select_for_update().get(pk=loan.copy_id)
        if not Loan.objects.filter(copy=copy, returned_at__isnull=True).exclude(pk=loan.pk).exists() and copy.status == 'BORROWED':
            copy.status = 'AVAILABLE'
            copy.save(update_fields=['status', 'updated_at'])
        _audit(request, 'LIBRARY_RETURN', 'Loan', loan.pk, f'Returned {copy.accession_number}; fine={fine}')
    messages.success(request, f'Return recorded for {loan.copy.book.title}.')
    return redirect('library_loans')


@staff_required
def reservation_list(request):
    records = LibraryReservation.objects.select_related('book', 'student').order_by('status', '-reserved_on')
    status = request.GET.get('status', 'ACTIVE')
    if status in {'ACTIVE', 'FULFILLED', 'CANCELLED'}:
        records = records.filter(status=status)
    return render(request, 'school/library_reservations.html', {'reservations': records[:300], 'status': status})


@staff_required
def reservation_create(request):
    form = LibraryReservationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        reservation = form.save(commit=False)
        reservation.reserved_on = timezone.localdate()
        reservation.status = 'ACTIVE'
        reservation.save()
        _audit(request, 'LIBRARY_RESERVATION', 'LibraryReservation', reservation.pk, f'{reservation.book.title} for {reservation.student.admission_number}')
        messages.success(request, 'Book reservation was recorded.')
        return redirect('reservation_list')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Reserve a book',
        'page_subtitle': 'Duplicate active reservations for the same student and title are blocked.',
        'cancel_url': 'reservation_list', 'submit_label': 'Create reservation',
    })


@staff_required
@require_POST
def reservation_fulfill(request, pk):
    item = get_object_or_404(LibraryReservation, pk=pk)
    if item.status == 'ACTIVE':
        item.status = 'FULFILLED'
        item.save(update_fields=['status', 'updated_at'])
        _audit(request, 'LIBRARY_RESERVATION_FULFILLED', 'LibraryReservation', item.pk, item.book.title)
        messages.success(request, 'Reservation marked as fulfilled.')
    return redirect('reservation_list')


@staff_required
@require_POST
def reservation_cancel(request, pk):
    item = get_object_or_404(LibraryReservation, pk=pk)
    if item.status == 'ACTIVE':
        item.status = 'CANCELLED'
        item.save(update_fields=['status', 'updated_at'])
        _audit(request, 'LIBRARY_RESERVATION_CANCEL', 'LibraryReservation', item.pk, item.book.title)
        messages.success(request, 'Reservation cancelled.')
    return redirect('reservation_list')


# ------------------------------ Academic setup -----------------------------
@staff_required
def academic_setup(request):
    return render(request, 'school/academic_setup.html', {
        'years': AcademicYear.objects.annotate(term_count=Count('terms')).order_by('-start_date'),
        'terms': Term.objects.select_related('academic_year').order_by('-academic_year__start_date', 'start_date'),
        'classes': ClassLevel.objects.annotate(student_count=Count('students')).order_by('id'),
        'subjects': Subject.objects.prefetch_related('class_level').order_by('name'),
        'grade_bands': GradeBand.objects.order_by('-minimum'),
        'streams_count': Stream.objects.count(),
    })


ACADEMIC_FORM_CONFIG = {
    'years': (AcademicYear, AcademicYearForm, 'Academic year', 'AcademicYear'),
    'terms': (Term, TermForm, 'Term', 'Term'),
    'classes': (ClassLevel, ClassLevelForm, 'Class / grade', 'ClassLevel'),
    'subjects': (Subject, SubjectForm, 'Subject', 'Subject'),
    'grading': (GradeBand, GradeBandForm, 'Grade band', 'GradeBand'),
}


@staff_required
def academic_record_edit(request, entity, pk=None):
    config = ACADEMIC_FORM_CONFIG.get(entity)
    if config is None:
        return HttpResponseForbidden('Unknown academic setup category.')
    model, form_class, label, model_label = config
    from .access_control import request_has_permission
    if entity != 'subjects' and not request_has_permission(request, 'academic.manage'):
        return HttpResponseForbidden('You do not have permission to change this part of the academic setup.')
    record = get_object_or_404(model, pk=pk) if pk is not None else None
    extra = {}
    if entity == 'terms' and record is None:
        extra['initial_year'] = AcademicYear.objects.filter(pk=request.GET.get('year') or 0).first()   # ?year=<id> preselects the year
    form = form_class(request.POST or None, instance=record, **extra)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        if isinstance(saved, AcademicYear) and saved.is_current:
            AcademicYear.objects.exclude(pk=saved.pk).update(is_current=False)
        elif isinstance(saved, Term) and saved.is_current:
            Term.objects.filter(academic_year=saved.academic_year).exclude(pk=saved.pk).update(is_current=False)
        _audit(request, 'UPDATE' if record else 'CREATE', model_label, saved.pk, str(saved))
        if isinstance(saved, AcademicYear) and record is None:
            # Guided set-up: a new year is followed straight away by its terms, with that year already chosen.
            messages.success(request, f'Academic year {saved.name} was saved. Now add its terms.')
            return redirect(f"{reverse('academic_record_create', args=['terms'])}?year={saved.pk}")
        messages.success(request, f'{label} record was saved.')
        return redirect('academic_setup')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': f'Edit {label}' if record else f'Add {label}',
        'page_subtitle': 'Academic structure affects student placement, examinations and reports.',
        'cancel_url': 'academic_setup', 'submit_label': f'Save {label.lower()}',
    })


# ------------------------------ Timetable ----------------------------------
@staff_required
def timetable_manage(request, pk=None):
    record = get_object_or_404(Lesson, pk=pk) if pk is not None else None
    form = LessonForm(request.POST or None, instance=record)
    if request.method == 'POST' and form.is_valid():
        lesson = form.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'Lesson', lesson.pk, str(lesson))
        messages.success(request, 'Timetable lesson was saved. Teacher, room and class/stream overlaps were checked.')
        return redirect('timetable')
    lessons = Lesson.objects.select_related('class_level', 'stream', 'subject', 'teacher').order_by('day', 'start_time', 'class_level__name')
    class_id = request.GET.get('class', '')
    if class_id:
        try:
            class_id = str(int(class_id))
            lessons = lessons.filter(class_level_id=class_id)
        except (TypeError, ValueError):
            class_id = ''
    return render(request, 'school/timetable_manage.html', {
        'form': form, 'lessons': lessons, 'classes': ClassLevel.objects.order_by('name'),
        'selected_class': class_id, 'editing': bool(record),
    })


@staff_required
@require_POST
def timetable_delete(request, pk):
    lesson = get_object_or_404(Lesson, pk=pk)
    ref = str(lesson)
    pk_value = lesson.pk
    lesson.delete()
    _audit(request, 'DELETE', 'Lesson', pk_value, ref)
    messages.success(request, 'Timetable lesson deleted.')
    return redirect('timetable')


# ------------------------------ Examinations -------------------------------
@staff_required
def examination_edit(request, pk=None):
    record = get_object_or_404(Examination, pk=pk) if pk is not None else None
    form = ExaminationForm(request.POST or None, instance=record)
    if request.method == 'POST' and form.is_valid():
        exam = form.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'Examination', exam.pk, str(exam))
        messages.success(request, 'Examination record was saved.')
        return redirect('examination_list')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Edit assessment' if record else 'Create CBE assessment',
        'page_subtitle': 'Choose the assessment activity and whether marks are entered as one overall subject score or as separate weighted papers. The term must belong to the selected academic year.',
        'cancel_url': 'examination_list', 'submit_label': 'Save assessment',
        'show_exam_nav': True,
    })


@staff_required
def subject_paper_ratio_list(request):
    """Show papers grouped by subject and allow adding a new paper ratio."""
    selected_subject_id = request.POST.get('subject') or request.GET.get('subject') or ''
    initial = {'subject': selected_subject_id} if selected_subject_id else None
    form = SubjectPaperForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        paper = form.save(commit=False)
        paper.save()
        _audit(request, 'CREATE', 'SubjectPaper', paper.pk,
               f'{paper.subject.name}: {paper.name}; out of {paper.maximum_marks}; ratio {paper.ratio}')
        messages.success(request, f'{paper.name} was added to {paper.subject.name}.')
        return redirect('subject_paper_ratio_list')

    subjects = Subject.objects.prefetch_related('papers').order_by('name')
    return render(request, 'school/subject_paper_ratios.html', {
        'subjects': subjects,
        'form': form,
        'selected_subject_id': str(selected_subject_id),
    })


@staff_required
def subject_paper_ratio_edit(request, pk):
    paper = get_object_or_404(SubjectPaper.objects.select_related('subject'), pk=pk)
    form = SubjectPaperForm(request.POST or None, instance=paper)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        _audit(request, 'UPDATE', 'SubjectPaper', saved.pk,
               f'{saved.subject.name}: {saved.name}; out of {saved.maximum_marks}; ratio {saved.ratio}')
        messages.success(request, f'{saved.name} was updated.')
        return redirect('subject_paper_ratio_list')
    return render(request, 'school/subject_paper_ratio_edit.html', {
        'form': form, 'paper': paper,
    })


@staff_required
@require_POST
def subject_paper_ratio_delete(request, pk):
    paper = get_object_or_404(SubjectPaper.objects.select_related('subject'), pk=pk)
    subject_name, paper_name = paper.subject.name, paper.name
    if PaperMark.objects.filter(subject_paper=paper).exists():
        messages.error(request, 'This paper has marks recorded. Deactivate or retain it; do not delete assessment history.')
    else:
        paper_pk = paper.pk
        paper.delete()
        _audit(request, 'DELETE', 'SubjectPaper', paper_pk, f'{subject_name}: {paper_name}')
        messages.success(request, f'{paper_name} was deleted from {subject_name}.')
    return redirect('subject_paper_ratio_list')


@staff_required
def examination_results(request, pk):
    exam = get_object_or_404(Examination.objects.select_related('academic_year', 'term', 'class_level'), pk=pk)
    students = Student.objects.filter(class_level=exam.class_level, status='ACTIVE').select_related('stream').order_by('stream__name', 'last_name', 'first_name')
    subjects = Subject.objects.filter(Q(class_level=exam.class_level) | Q(class_level__isnull=True)).distinct().order_by('name')
    marks = Mark.objects.filter(examination=exam, student__in=students).select_related('subject')
    if not subjects.exists():
        subjects = Subject.objects.filter(pk__in=marks.values('subject_id')).order_by('name')
    by_student = {}
    for mark in marks:
        by_student.setdefault(mark.student_id, {})[mark.subject_id] = mark
    grade_bands = list(GradeBand.objects.order_by('-minimum'))
    rows = []
    for student in students:
        row_marks = by_student.get(student.pk, {})
        scored = [row_marks[s.pk].score for s in subjects if s.pk in row_marks]
        total = sum(scored, Decimal('0.00'))
        possible = exam.maximum_marks * len(scored)
        percentage = (total * Decimal('100') / possible) if possible else None
        grade = None
        if percentage is not None:
            grade = next(
                (band for band in grade_bands if band.minimum <= percentage <= band.maximum),
                None,
            )
        rows.append({'student': student, 'marks': row_marks, 'scores': [{'subject': subject, 'mark': row_marks.get(subject.pk)} for subject in subjects], 'total': total, 'possible': possible, 'percentage': percentage, 'has_percentage': percentage is not None, 'grade': grade})
    if request.GET.get('format') == 'csv':
        import csv
        from django.http import HttpResponse
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="exam_{exam.pk}_results.csv"'
        writer = csv.writer(response)
        writer.writerow(['Admission number', 'Student', 'Class / grade', 'Stream'] + [s.name for s in subjects] + ['Total', 'Possible', 'Percent', 'Achievement level / interpretation'])
        for r in rows:
            writer.writerow([r['student'].admission_number, r['student'].full_name, exam.class_level.name, r['student'].stream.name if r['student'].stream else ''] + [r['marks'][s.pk].score if s.pk in r['marks'] else '' for s in subjects] + [r['total'], r['possible'], f"{r['percentage']:.2f}" if r['percentage'] is not None else '', str(r['grade']) if r['grade'] else ''])
        return response
    return render(request, 'school/examination_results.html', {'exam': exam, 'subjects': subjects, 'rows': rows})


# ------------------------------ Announcements ------------------------------
@staff_required
def announcement_list(request):
    records = Announcement.objects.select_related('created_by').order_by('-publish_from')
    query = request.GET.get('q', '').strip()
    if query:
        records = records.filter(Q(title__icontains=query) | Q(message__icontains=query))
    return render(request, 'school/announcement_list.html', {'announcements': records[:200], 'query': query, 'now': timezone.now()})


@staff_required
def announcement_edit(request, pk=None):
    record = get_object_or_404(Announcement, pk=pk) if pk is not None else None
    initial = None
    if not record:
        initial = {'publish_from': timezone.localtime().replace(second=0, microsecond=0).strftime('%Y-%m-%dT%H:%M')}
    form = AnnouncementForm(request.POST or None, instance=record, initial=initial)
    if request.method == 'POST' and form.is_valid():
        announcement = form.save(commit=False)
        if not record:
            announcement.created_by = request.user
        announcement.save()
        _audit(request, 'UPDATE' if record else 'CREATE', 'Announcement', announcement.pk, announcement.title)
        messages.success(request, 'Announcement was saved.')
        return redirect('announcement_list')
    return render(request, 'school/operations_form.html', {
        'form': form, 'page_title': 'Edit announcement' if record else 'Create announcement',
        'page_subtitle': 'Choose the audience and publication window carefully.',
        'cancel_url': 'announcement_list', 'submit_label': 'Save announcement',
    })


@staff_required
@require_POST
def announcement_delete(request, pk):
    item = get_object_or_404(Announcement, pk=pk)
    title = item.title
    pk_value = item.pk
    item.delete()
    _audit(request, 'DELETE', 'Announcement', pk_value, title)
    messages.success(request, 'Announcement deleted.')
    return redirect('announcement_list')


@staff_required
def lesson_subject_options(request):
    level_id = request.GET.get('class_level', '').strip()
    if not level_id:
        return JsonResponse({'subjects': []})
    try:
        level_id = int(level_id)
    except (TypeError, ValueError):
        return JsonResponse({'subjects': []})
    level = ClassLevel.objects.filter(pk=level_id).first()
    if not level:
        return JsonResponse({'subjects': []})
    subjects = Subject.objects.filter(Q(class_level=level) | Q(class_level__isnull=True)).distinct().order_by('name')
    return JsonResponse({'subjects': list(subjects.values('id', 'name'))})


# ------------------------------ Stream AJAX --------------------------------
@staff_required
def stream_options(request):
    level_id = request.GET.get('class_level', '').strip()
    if not level_id:
        return JsonResponse({'streams': []})
    profile = get_current_school()
    from .cbc import allowed_grades as _allowed
    allowed = _allowed(profile)
    try:
        level_id = int(level_id)
    except (TypeError, ValueError):
        return JsonResponse({'streams': []})
    level = ClassLevel.objects.filter(pk=level_id, name__in=allowed).first()
    if not level:
        return JsonResponse({'streams': []})
    return JsonResponse({'streams': list(Stream.objects.filter(class_level=level).order_by('name').values('id', 'name'))})
