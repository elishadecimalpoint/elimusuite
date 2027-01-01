from .tenant import get_current_school
from datetime import timedelta
from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django import forms
from django.db.models import Sum, Count, Q
from django.db import transaction, IntegrityError
from django.http import HttpResponse, HttpResponseForbidden
from django.utils.dateparse import parse_date
from openpyxl import Workbook, load_workbook
from django.http import JsonResponse
from django.shortcuts import render, get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from .forms import StudentForm, GuardianForm, PromotionForm, StreamForm
from .models import Student, StaffMember, Payment, FeeCharge, Book, BookCopy, Loan, AttendanceRecord, Examination, Announcement, ClassLevel, Stream, Guardian, AuditEvent, StudentPromotion, AcademicYear, SchoolProfile, ClassProgressionRule, AdmissionNumberConfig


def staff_required(view):
    """Require a logged-in Django staff account for school administration screens."""
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not (request.user.is_staff or request.user.is_superuser):
            return HttpResponseForbidden('This page is available to authorised school staff only.')
        return view(request, *args, **kwargs)
    return wrapped


class CBCClassForm(forms.Form):
    grade = forms.ChoiceField(label='Grade', choices=())
    names = forms.CharField(label='Stream name(s)', max_length=200,
                            widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Yellow   or   Yellow, Blue, Green'}),
                            help_text='One name, or several separated by commas. Leave as the grade name if the grade has a single class.')

    def __init__(self, *args, grades=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['grade'].choices = [('', 'Select grade')] + [(g, g) for g in grades]
        self.fields['grade'].widget.attrs['class'] = 'form-select'

    def clean_names(self):
        names = [n.strip()[:40] for n in self.cleaned_data['names'].split(',') if n.strip()]
        if not names:
            raise forms.ValidationError('Enter at least one stream name.')
        return list(dict.fromkeys(names))


@staff_required
def stream_management(request):
    from .cbc import allowed_grades as _allowed, level_type_for, sort_key, CATEGORY_CHOICES
    profile = get_current_school()
    grades = _allowed(profile)
    selected_class_id = (request.GET.get('class_level') or '').strip()
    form = CBCClassForm(request.POST or None, grades=grades)
    if request.method == 'POST' and request.POST.get('action') == 'delete':
        stream = get_object_or_404(Stream, pk=request.POST.get('stream'))
        if stream.students.exists():
            messages.error(request, f'{stream} has learners; move them before deleting the stream.')
        else:
            stream.delete()
            messages.success(request, 'Stream deleted.')
        return redirect('stream_management')
    if request.method == 'POST' and form.is_valid():
        grade = form.cleaned_data['grade']
        level = ClassLevel.objects.filter(name=grade).first()
        if not level:
            level = ClassLevel.objects.create(name=grade, level_type=level_type_for(grade))
        added = []
        for name in form.cleaned_data['names']:
            if Stream.objects.filter(class_level=level, name__iexact=name).exists():
                messages.warning(request, f'{grade} {name} already exists.')
                continue
            stream = Stream.objects.create(class_level=level, name=name)
            AuditEvent.objects.create(user=request.user, action='CREATE', model_name='Stream', object_reference=str(stream.pk), details=f'{stream.name} under {grade}')
            added.append(name)
        if added:
            messages.success(request, f'Registered {grade}: {", ".join(added)}.')
        return redirect(f'/streams/?class_level={level.pk}')
    class_levels = sorted(ClassLevel.objects.filter(name__in=grades), key=lambda l: sort_key(l.name))
    if selected_class_id and not any(str(l.pk) == selected_class_id for l in class_levels):
        selected_class_id = ''
    streams = Stream.objects.select_related('class_level').filter(class_level__in=class_levels).annotate(learners=Count('students', filter=Q(students__status='ACTIVE')))
    if selected_class_id:
        streams = streams.filter(class_level_id=selected_class_id)
    streams = sorted(streams, key=lambda s: (sort_key(s.class_level.name), s.name))
    cats = set(profile.categories if profile else [])
    return render(request, 'school/stream_management.html', {
        'form': form, 'streams': streams, 'class_levels': class_levels, 'selected_class_id': str(selected_class_id),
        'categories': [(label, c in cats) for c, label in CATEGORY_CHOICES], 'grades': grades,
    })


LANDING_FEATURES = [
    ('👩🏾‍🎓', 'Learners & admissions', 'Registration, Excel import, promotion, admission register and an online admission form.'),
    ('💳', 'Fees, M-Pesa & banks', 'Fee structures, receipts, balances, M-Pesa paybill / STK push and bank payment notifications.'),
    ('📊', 'Exams & analysis', 'Marks entry (each teacher sets the "out of"), merit lists, subject and stream analysis, trends.'),
    ('📄', 'CBC report cards', 'Competencies, values and remarks; PDF with QR verification; share with parents on WhatsApp.'),
    ('🗓️', 'Timetable', 'Automatic clash-free timetable, drag and drop, Week A / B, and a substitute-teacher planner.'),
    ('📨', 'Messages to parents', 'Information, results and fee balances by SMS and the parent portal; automatic month-end fee reminders.'),
    ('🛏️', 'Boarding & welfare', 'Hostels and beds, exeat passes, discipline, sick bay and clubs.'),
    ('💼', 'Payroll', 'BOM and support staff: PAYE, NSSF, SHA, housing levy, loans, P9 forms and bank files.'),
    ('📦', 'Stores & bursaries', 'Stock control with reorder alerts; bursaries and sponsor statements.'),
    ('🧾', 'Accounts (IPSAS)', 'Cashbook, journals, budgets, fixed assets and IPSAS-format annual reports.'),
    ('🚌', 'Transport', 'Routes and charges added straight to the fee balance; vehicles and riders.'),
    ('📚', 'esedu Repository', 'Exams, notes, schemes of work and curriculum designs, free for members.'),
    ('🚪', 'Gate attendance', 'Learner ID cards with QR codes; scan in and out at the gate, SMS to parents, absence alerts.'),
    ('🖼️', 'CBC portfolios', 'Photos and documents of learners\' projects with competency levels; parents see them in the portal.'),
    ('🔐', 'Security & backups', 'Two-step sign-in by SMS code for principals and bursars; nightly backups the school can download.'),
]


def home(request):
    """Public landing page for visitors; the dashboard for signed-in users."""
    if request.user.is_authenticated:
        return dashboard(request)
    from .pricing import term_price, annual_price, vat_rate, split, quotes_for
    from .subscription import TRIAL_DAYS
    return render(request, 'school/landing.html', {
        'features': LANDING_FEATURES, 'trial_days': TRIAL_DAYS, 'term_price': term_price(), 'annual_price': annual_price(), 'vat_rate': vat_rate(),
        'term': split(term_price()), 'year': split(annual_price()), 'saving': quotes_for()['year']['saving']})


@login_required
def dashboard(request):
    if not (request.user.is_staff or request.user.is_superuser):
        if Guardian.objects.filter(user=request.user).exists() or Student.objects.filter(user=request.user).exists():
            return redirect('portal_home')
        return HttpResponseForbidden('The school dashboard is available to authorised school staff only.')
    today = timezone.localdate()
    from .access_control import request_has_permission
    can_view_finance = request_has_permission(request, 'finance.view')
    # Do not even calculate financial aggregates for roles without finance access.
    charges = (FeeCharge.objects.aggregate(total=Sum('amount'))['total'] or 0) if can_view_finance else 0
    payments = (Payment.objects.filter(status='ACTIVE').aggregate(total=Sum('amount'))['total'] or 0) if can_view_finance else 0
    recent_students = Student.objects.select_related('class_level', 'stream').order_by('-created_at')[:6]
    from .cbc import sort_key
    class_stats = sorted(ClassLevel.objects.annotate(student_total=Count('students', filter=Q(students__status='ACTIVE'), distinct=True), stream_total=Count('streams', distinct=True)),
                         key=lambda c: sort_key(c.name))
    for i, c in enumerate(class_stats):
        c.palette = i % 10
    week_start = today - timedelta(days=6)
    admission_counts = dict(
        Student.objects.filter(admission_date__range=(week_start, today))
        .values('admission_date')
        .annotate(total=Count('id'))
        .values_list('admission_date', 'total')
    )
    last_7_days = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        last_7_days.append({'label': day.strftime('%a'), 'count': admission_counts.get(day, 0)})
    max_admissions = max([item['count'] for item in last_7_days] + [1])
    student_totals = Student.objects.aggregate(
        total=Count('id'),
        active=Count('id', filter=Q(status='ACTIVE')),
    )
    active_student_count = student_totals['active'] or 0
    attendance_summary = AttendanceRecord.objects.filter(date=today).aggregate(
        total=Count('id'),
        present=Count('id', filter=Q(status='PRESENT')),
        absent=Count('id', filter=Q(status='ABSENT')),
    )
    school_class_count = ClassLevel.objects.count()
    staff_total = StaffMember.objects.filter(active=True).count()
    context = {
        'student_count': active_student_count,
        'total_students': student_totals['total'] or 0,
        'staff_count': staff_total,
        'book_titles': Book.objects.count(),
        'available_copies': BookCopy.objects.filter(status='AVAILABLE').count(),
        'active_loans': Loan.objects.filter(returned_at__isnull=True).count(),
        'overdue_loans': Loan.objects.filter(returned_at__isnull=True, due_date__lt=today).count(),
        'today_attendance': attendance_summary['total'] or 0,
        'present_today': attendance_summary['present'] or 0,
        'absent_today': attendance_summary['absent'] or 0,
        'average_class_size': round(active_student_count / school_class_count) if school_class_count else 0,
        'student_staff_ratio': round(active_student_count / staff_total) if staff_total else 0,
        'exam_count': Examination.objects.count(),
        'total_charges': charges, 'total_payments': payments, 'fee_balance': charges - payments,
        'can_view_finance': can_view_finance,
        'recent_announcements': Announcement.objects.filter(publish_from__lte=timezone.now()).filter(Q(publish_until__isnull=True) | Q(publish_until__gte=timezone.now())).order_by('-publish_from')[:4],
        'recent_students': recent_students, 'class_stats': class_stats,
        'admission_days': last_7_days, 'max_admissions': max_admissions,
        'class_count': school_class_count, 'stream_count': Stream.objects.count(),
        'student_count_safe': max(active_student_count, 1), 'today': today,
        'guardian_count': Guardian.objects.count(),
        'greeting': 'Good morning' if timezone.localtime().hour < 12 else 'Good afternoon' if timezone.localtime().hour < 17 else 'Good evening',
        'attendance_rate': round(100 * (attendance_summary['present'] or 0) / attendance_summary['total']) if attendance_summary['total'] else None,
    }
    try:
        from schoolplus import kpis
        context['perf'] = kpis.performance(with_finance=can_view_finance)
        context['registers_missing'] = kpis.registers_missing() if request_has_permission(request, 'attendance.view') else []
    except Exception:    # the dashboard must always open, even if a figure cannot be worked out
        import logging
        logging.getLogger(__name__).exception('dashboard performance panel failed')
        context['perf'], context['registers_missing'] = None, []
    from community.models import SchoolEvent
    from .dashboard_widgets import area_chart, days_back, donut, month_grid
    days = days_back(today)
    marks = {(r['date'], r['status']): r['n'] for r in AttendanceRecord.objects.filter(date__range=(days[0], today)).values('date', 'status').annotate(n=Count('id'))}
    marked_days = {d for d, _ in marks}
    days = [d for d in days if d in marked_days] or days
    context['attendance_chart'] = area_chart([d.strftime('%d %b') for d in days], [
        ('Present', [marks.get((d, 'PRESENT'), 0) + marks.get((d, 'LATE'), 0) for d in days]), ('Absent', [marks.get((d, 'ABSENT'), 0) for d in days])])
    context['attendance_marked'] = bool(marks)
    genders = dict(Student.objects.filter(status='ACTIVE').values_list('gender').annotate(n=Count('id')))
    choices = dict(Student._meta.get_field('gender').choices or [])
    context['gender_donut'] = donut([(choices.get(k) or 'Not set', n) for k, n in sorted(genders.items(), key=lambda x: str(x[0]))])
    first = today.replace(day=1)
    events = list(SchoolEvent.objects.filter(Q(start_date__gte=first) | Q(end_date__gte=first)).order_by('start_date')[:60])
    busy = set()
    for e in events:
        for n in range(min(((e.end_date or e.start_date) - e.start_date).days + 1, 62)):
            busy.add(e.start_date + timedelta(days=n))
    context['calendar'] = month_grid(today, busy)
    context['upcoming_events'] = [e for e in events if (e.end_date or e.start_date) >= today][:4]
    return render(request, 'school/dashboard.html', context)

@staff_required
def student_list(request):
    students = Student.objects.select_related('class_level', 'stream').prefetch_related('guardians').order_by('class_level__name', 'stream__name', 'last_name', 'first_name')
    query = request.GET.get('q', '').strip()
    class_id = request.GET.get('class', '').strip()
    status = request.GET.get('status', '').strip()
    gender = request.GET.get('gender', '').strip()
    if query:
        students = students.filter(Q(admission_number__icontains=query) | Q(first_name__icontains=query) | Q(middle_name__icontains=query) | Q(last_name__icontains=query) | Q(guardians__full_name__icontains=query) | Q(guardians__phone__icontains=query)).distinct()
    if class_id:
        try:
            class_id = str(int(class_id))
            students = students.filter(class_level_id=class_id)
        except (TypeError, ValueError):
            class_id = ''
    if status in {'ACTIVE', 'TRANSFERRED', 'COMPLETED', 'INACTIVE'}:
        students = students.filter(status=status)
    if gender:
        students = students.filter(gender=gender)
    paginator = Paginator(students, 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    context = {
        'page_obj': page_obj, 'students': page_obj.object_list, 'query': query,
        'selected_class': class_id, 'selected_status': status, 'selected_gender': gender,
        'classes': ClassLevel.objects.order_by('name'),
        'active_count': Student.objects.filter(status='ACTIVE').count(),
        'all_count': Student.objects.count(), 'transferred_count': Student.objects.filter(status='TRANSFERRED').count(),
        'completed_count': Student.objects.filter(status='COMPLETED').count(),
    }
    return render(request, 'school/student_list.html', context)

def generate_admission_number():
    """Generate the next school admission number inside a database transaction."""
    with transaction.atomic():
        config = AdmissionNumberConfig.objects.select_for_update().filter(name='Default').first()
        if config is None:
            config = AdmissionNumberConfig.objects.create(name='Default', prefix='SCH', include_year=True, digits=4, next_number=1)
        while True:
            parts = [config.prefix.strip()] if config.prefix.strip() else []
            if config.include_year:
                parts.append(str(timezone.localdate().year))
            parts.append(str(config.next_number).zfill(config.digits))
            candidate = '/'.join(parts)
            config.next_number += 1
            config.save(update_fields=['next_number', 'updated_at'])
            if not Student.objects.filter(admission_number=candidate).exists():
                return candidate


@staff_required
def student_create(request):
    form = StudentForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        student = form.save(commit=False)
        if not student.admission_number.strip():
            student.admission_number = generate_admission_number()
        student.save()
        form.save_m2m()
        g_note = form.save_guardian(student)
        AuditEvent.objects.create(user=request.user, action='CREATE', model_name='Student', object_reference=student.admission_number, details='Student profile created')
        messages.success(request, f'Student {student.full_name} was registered successfully.')
        if g_note:
            messages.info(request, g_note)
        if request.POST.get('save_and_add'):
            return redirect('student_create')
        note = form.save_transport(student, request.user)
        if note:
            messages.info(request, note)
        return redirect('student_detail', pk=student.pk)
    return render(request, 'school/student_form.html', {'form': form, 'page_heading': 'Register a student', 'submit_label': 'Save student'})

@staff_required
def student_detail(request, pk):
    student = get_object_or_404(Student.objects.select_related('class_level', 'stream').prefetch_related('guardians'), pk=pk)
    from .access_control import request_has_permission
    can_view_finance = request_has_permission(request, 'finance.view')
    if can_view_finance:
        from .funds import account
        acc = account(student)
        charges, payments, transport_balance = acc['fees']['charged'], acc['fees']['paid'], acc['transport']['balance']
        others_balance = acc['others']['balance']
    else:
        transport_balance = others_balance = 0
        # Financial figures are not calculated or sent to non-finance staff roles.
        charges, payments = 0, 0
    attendance = student.attendance_records.order_by('-date')[:8]
    from transport import services as tsv
    t_assign = tsv.active_assignment(student)
    t_term = tsv.current_term()
    t_charge = tsv.transport_charge(student, t_term) if (t_term and t_assign) else None
    loans = student.library_loans.select_related('copy__book').order_by('-issued_at')[:8]
    return render(request, 'school/student_detail.html', {
        'student': student, 'charges': charges, 'payments': payments,
        'balance': charges - payments, 'transport_balance': transport_balance, 'others_balance': others_balance, 'can_view_finance': can_view_finance,
        'attendance': attendance, 'loans': loans, 't_assign': t_assign, 't_term': t_term, 't_charge': t_charge,
        't_due': tsv.term_charge(t_assign.route, t_term, t_assign.trip_type) if (t_assign and t_term) else None,
        'promotion_history': student.promotion_history.select_related('from_class','from_stream','to_class','to_stream').order_by('-effective_date')[:10],
    })

@staff_required
def student_edit(request, pk):
    student = get_object_or_404(Student, pk=pk)
    form = StudentForm(request.POST or None, request.FILES or None, instance=student)
    if request.method == 'POST' and form.is_valid():
        student = form.save()
        g_note = form.save_guardian(student)
        AuditEvent.objects.create(user=request.user, action='UPDATE', model_name='Student', object_reference=student.admission_number, details='Student profile updated')
        messages.success(request, f'Changes to {student.full_name} were saved.')
        if g_note:
            messages.info(request, g_note)
        note = form.save_transport(student, request.user)
        if note:
            messages.info(request, note)
        return redirect('student_detail', pk=student.pk)
    return render(request, 'school/student_form.html', {'form': form, 'student': student, 'page_heading': 'Edit student profile', 'submit_label': 'Save changes'})

@staff_required
@require_POST
def student_delete(request, pk):
    student = get_object_or_404(Student, pk=pk)
    if student.fee_charges.exists() or student.payments.exists() or student.marks.exists() or student.attendance_records.exists() or student.library_loans.exists():
        messages.error(request, 'This student has academic, finance, attendance or library history. Change the student status instead of deleting the record.')
        return redirect('student_detail', pk=pk)
    reference = student.admission_number
    name = student.full_name
    student.delete()
    AuditEvent.objects.create(user=request.user, action='DELETE', model_name='Student', object_reference=reference, details='Student profile deleted')
    messages.success(request, f'{name} was deleted.')
    return redirect('student_list')

@staff_required
def modules(request):
    """Show only modules the signed-in user is authorised to open."""
    from .access_control import request_has_permission
    cards = [
      ('Students & Admissions','Register students, manage profiles, guardians and class placement','/students/','students.view'),
      ('Parents & Guardians','Register, search and update guardian contacts','/guardians/','guardians.view'),
      ('Student Promotion','Promote students in batches and retain placement history','/students/promote/','students.promote'),
      ('Automatic Promotion','Move every class up a grade; the senior-most class becomes "Class of <year>"','/students/promote/auto/','students.promote'),
      ('Academic Setup','Years, terms, classes, streams and subjects','/academic/','academic.view'),
      ('Staff','Teacher and non-teaching staff records','/staff/','staff.view'),
      ('Fees & Finance','Fee structures, charges, payment allocation, receipts, statements, arrears and reconciliation','/finance/','finance.view'),
      ('Transport Billing','School bus routes, term rates, student assignments, separate transport invoices and payments','/transport/','transport.view'),
      ('Examinations','Manage exams, enter marks and print/export results','/examinations/','exams.view'),
      ('Subject Paper Ratios','Configure subject papers, maximum marks and weighting ratios','/examinations/subject-paper-ratios/','exams.create'),
      ('Attendance','Daily register, status and attendance reports','/attendance/','attendance.view'),
      ('Timetable','View lessons by class and weekday','/timetable/','timetable.view'),
      ('Library Catalogue','Titles, authors, ISBN, category and shelf','/library/','library.view'),
      ('Library Circulation','Issue, due dates, returns and overdue tracking','/library/loans/','library.view'),
      ('Reservations','Book reservations and their status','/library/reservations/','library.view'),
      ('Family Portal','Linked parent/student academic, attendance and fee view','/portal/','portal.view'),
      ('SMS Notifications','Send and track SMS notifications','/communications/sms/','sms.manage'),
      ('Communication','Announcements for parents, students and staff','/announcements/','announcements.view'),
      ('User Access & Roles','Assign school roles and individual permissions','/school/users/','users.manage'),
    ]
    if request.user.is_superuser:
        cards.extend([
          ('Platform Schools','Register, approve, activate and suspend schools','/platform/schools/',None),
          ('School Settings','School identity and contact details','/admin/school/schoolprofile/',None),
          ('Audit Log','Administrative event records','/admin/school/auditevent/',None),
        ])
    visible_cards = [card for card in cards if card[3] is None or request_has_permission(request, card[3])]
    return render(request, 'school/modules.html', {'cards': visible_cards})

def favicon(request):
    """Small built-in SVG icon so browsers do not receive a 404 for /favicon.ico."""
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#315ce8"/><text x="32" y="45" text-anchor="middle" font-family="Arial,sans-serif" font-size="42" font-weight="700" fill="#ffffff">E</text></svg>"""
    return HttpResponse(svg, content_type='image/svg+xml; charset=utf-8')


def health_check(request):
    from django.db import connection
    try:
        connection.ensure_connection()
    except Exception:
        return JsonResponse({'status':'unhealthy','database':'unavailable'}, status=503)
    return JsonResponse({'status':'ok','database':'ok'})


@staff_required
def guardian_list(request):
    guardians = Guardian.objects.prefetch_related('students').order_by('full_name')
    query = request.GET.get('q', '').strip()
    if query:
        guardians = guardians.filter(Q(full_name__icontains=query) | Q(phone__icontains=query) | Q(email__icontains=query) | Q(students__admission_number__icontains=query) | Q(students__first_name__icontains=query) | Q(students__last_name__icontains=query)).distinct()
    page_obj = Paginator(guardians, 25).get_page(request.GET.get('page'))
    return render(request, 'school/guardian_list.html', {'page_obj':page_obj,'guardians':page_obj.object_list,'query':query,'guardian_count':Guardian.objects.count()})

@staff_required
def guardian_create(request):
    form = GuardianForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        guardian = form.save()
        AuditEvent.objects.create(user=request.user, action='CREATE', model_name='Guardian', object_reference=str(guardian.pk), details=f'Guardian record created: {guardian.full_name}')
        messages.success(request, f'Guardian {guardian.full_name} was created. You can now link them to a student.')
        return redirect('guardian_detail', pk=guardian.pk)
    return render(request, 'school/guardian_form.html', {'form':form,'page_heading':'Register parent / guardian','submit_label':'Save guardian'})

@staff_required
def guardian_edit(request, pk):
    guardian = get_object_or_404(Guardian, pk=pk)
    form = GuardianForm(request.POST or None, instance=guardian)
    if request.method == 'POST' and form.is_valid():
        guardian = form.save()
        AuditEvent.objects.create(user=request.user, action='UPDATE', model_name='Guardian', object_reference=str(guardian.pk), details=f'Guardian record updated: {guardian.full_name}')
        messages.success(request, 'Guardian details have been updated.')
        return redirect('guardian_detail', pk=guardian.pk)
    return render(request, 'school/guardian_form.html', {'form':form,'guardian':guardian,'page_heading':'Edit parent / guardian','submit_label':'Save changes'})

@staff_required
def guardian_detail(request, pk):
    guardian = get_object_or_404(Guardian.objects.prefetch_related('students__class_level','students__stream'), pk=pk)
    return render(request, 'school/guardian_detail.html', {'guardian':guardian})

@staff_required
def student_promotion(request):
    initial = {'effective_date': timezone.localdate()}
    if request.method == 'GET' and request.GET.get('current_class'):
        initial['current_class'] = request.GET.get('current_class')
        rule = ClassProgressionRule.objects.filter(from_class_id=request.GET.get('current_class'), active=True).select_related('to_class').first()
        if rule:
            initial['to_class'] = rule.to_class_id
    form = PromotionForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        students = list(form.cleaned_data['students'].select_related('class_level','stream'))
        source_class = form.cleaned_data['current_class']
        target_class = form.cleaned_data['to_class']; target_stream = form.cleaned_data['to_stream']
        if source_class and any(s.class_level_id != source_class.id for s in students):
            messages.error(request, 'All selected students must belong to the selected current class.')
        elif any(s.class_level_id == target_class.id and s.stream_id == (target_stream.id if target_stream else None) for s in students):
            messages.error(request, 'At least one selected student is already in the destination class and stream. Remove those students and try again.')
        else:
            with transaction.atomic():
                for student in students:
                    old_class, old_stream = student.class_level, student.stream
                    StudentPromotion.objects.create(student=student, from_class=old_class, from_stream=old_stream,
                        to_class=target_class, to_stream=target_stream, effective_date=form.cleaned_data['effective_date'],
                        academic_year=form.cleaned_data['academic_year'], notes=form.cleaned_data['notes'], processed_by=request.user)
                    student.class_level = target_class; student.stream = target_stream; student.save(update_fields=['class_level','stream','updated_at'])
                    AuditEvent.objects.create(user=request.user, action='PROMOTION', model_name='Student', object_reference=student.admission_number,
                        details=f'Promoted from {old_class.name} to {target_class.name}' + (f' / {target_stream.name}' if target_stream else ''))
            messages.success(request, f'{len(students)} student(s) were moved from {source_class.name if source_class else "their recorded classes"} to {target_class.name}. Promotion history has been recorded.')
            return redirect('student_promotion')
    history = StudentPromotion.objects.select_related('student','from_class','to_class','from_stream','to_stream','processed_by').order_by('-effective_date')[:30]
    rules = ClassProgressionRule.objects.filter(active=True).select_related('from_class','to_class').order_by('from_class__name')
    return render(request, 'school/student_promotion.html', {'form':form,'history':history,'rules':rules,'classes':ClassLevel.objects.order_by('name')})


@staff_required
def student_auto_promotion(request):
    """Promote every class up one grade in one go. The senior-most class (Grade 6, 9 or 12) becomes "Class of <year>"."""
    import secrets
    from . import autopromote, cbc
    from .models import AcademicYear
    profile = get_current_school()
    today = timezone.localdate()
    try:
        year = int(request.POST.get('year') or request.GET.get('year') or today.year)
    except (TypeError, ValueError):
        year = today.year
    year = min(max(year, 2000), 2100)
    options = cbc.final_grade_options(profile)
    if request.method == 'POST' and profile is not None:
        action = request.POST.get('action')
        if action == 'save_final':
            choice = (request.POST.get('final_grade') or '').strip()
            if choice in [g for g, _ in options]:
                profile.final_grade = choice
                profile.save(update_fields=['final_grade', 'updated_at'])
                messages.success(request, f'The senior-most class is now {choice}. Its learners become "Class of {year}" when you promote.')
            else:
                messages.error(request, 'Choose one of the classes in the list.')
            return redirect(f"{request.path}?year={year}")
        if action == 'run':
            token = request.session.pop('autopromo_token', None)
            effective = parse_date(request.POST.get('effective_date') or '') or today
            if not token or token != request.POST.get('token'):
                messages.error(request, 'This promotion form has expired or was already used, so nothing was changed. Check the preview and try again.')
            elif request.POST.get('confirm') != 'yes':
                messages.error(request, 'Tick the box to confirm. Nothing was changed.')
            elif not cbc.final_grade_for(profile):
                messages.error(request, 'Choose the senior-most class first.')
            else:
                year_obj = AcademicYear.objects.filter(pk=request.POST.get('academic_year') or 0).first()
                from .annual_promotion import run_school_promotion_once
                result = run_school_promotion_once(profile, year, effective, request.user, academic_year=year_obj)
                if result.get('already_run'):
                    messages.error(request, f'Promotion for {year} has already been completed for this school. No learners were moved again.')
                else:
                    messages.success(request, f'{result["moved"]} learner(s) moved up one class and {result["graduated"]} learner(s) placed in "{result["alumni"]}".'
                                     + (f' {result["streams_created"]} stream(s) were created in the new classes so learners stay in their stream.' if result['streams_created'] else ''))
            return redirect(f"{request.path}?year={year}")
    plan = autopromote.build_plan(profile, year)
    already_run = AuditEvent.objects.filter(action='AUTO_PROMOTION_RUN', model_name='SchoolProfile', object_reference=str(year)).exists()
    token = secrets.token_hex(12)
    request.session['autopromo_token'] = token
    return render(request, 'school/student_auto_promotion.html', {
        'plan': plan, 'options': options, 'final': cbc.final_grade_for(profile), 'year': year, 'today': today, 'token': token,
        'already_run': already_run, 'years': AcademicYear.objects.order_by('-start_date')[:6]})


@staff_required
def admission_register(request):
    """Formal, filterable admission register with print and CSV export."""
    students = Student.objects.select_related('class_level','stream').prefetch_related('guardians').order_by('admission_date','admission_number')
    class_id = request.GET.get('class', '').strip()
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()
    status = request.GET.get('status', '').strip()
    query = request.GET.get('q', '').strip()
    if class_id:
        try:
            class_id = str(int(class_id))
            students = students.filter(class_level_id=class_id)
        except (TypeError, ValueError):
            class_id = ''
    parsed_start = parse_date(start_date) if start_date else None
    parsed_end = parse_date(end_date) if end_date else None
    if parsed_start: students = students.filter(admission_date__gte=parsed_start)
    if parsed_end: students = students.filter(admission_date__lte=parsed_end)
    if status in {'ACTIVE', 'TRANSFERRED', 'COMPLETED', 'INACTIVE'}: students = students.filter(status=status)
    if query: students = students.filter(Q(admission_number__icontains=query)|Q(first_name__icontains=query)|Q(middle_name__icontains=query)|Q(last_name__icontains=query)).distinct()
    students = list(students)
    profile = get_current_school()
    if request.GET.get('format') == 'csv':
        import csv
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="admission_register.csv"'
        writer = csv.writer(response)
        writer.writerow(['No.','Admission Number','Student Name','Gender','Date of Birth','Class / Grade','Stream','Date Admitted','Guardian(s)','Guardian Phone(s)','Status'])
        for i, student in enumerate(students, 1):
            guardians = list(student.guardians.all())
            writer.writerow([i, student.admission_number, student.full_name, student.get_gender_display(), student.date_of_birth or '', student.class_level.name, student.stream.name if student.stream else '', student.admission_date, '; '.join(g.full_name for g in guardians), '; '.join(g.phone for g in guardians), student.get_status_display()])
        return response
    return render(request, 'school/admission_register.html', {'students':students,'profile':profile,'classes':ClassLevel.objects.order_by('name'),'selected_class':class_id,'start_date':start_date,'end_date':end_date,'selected_status':status,'query':query,'printed_on':timezone.localdate(),'date_filter_warning': bool((start_date and not parsed_start) or (end_date and not parsed_end))})

IMPORT_COLUMNS = ['admission_number','first_name','middle_name','last_name','date_of_birth','gender','class_name','stream_name','admission_date','status','guardian_name','guardian_relationship','guardian_phone','guardian_email','guardian_address']
# Compulsory columns: every learner row must have these filled in.
IMPORT_REQUIRED_COLUMNS = ['admission_number','first_name','last_name','class_name']
IMPORT_COLUMN_HELP = {
    'admission_number': 'Unique admission number, e.g. 2026/001',
    'first_name': "Learner's first name",
    'middle_name': 'Optional',
    'last_name': "Learner's last name / surname",
    'date_of_birth': 'YYYY-MM-DD, e.g. 2014-05-14',
    'gender': 'F, M or OTHER',
    'class_name': 'Must match a class/grade in the system exactly (see list below)',
    'stream_name': 'Optional; must belong to the class (see list below)',
    'admission_date': 'YYYY-MM-DD; leave blank for today',
    'status': 'ACTIVE (default), TRANSFERRED, COMPLETED or INACTIVE',
    'guardian_name': "Parent/guardian's full name (fill together with phone)",
    'guardian_relationship': 'e.g. Mother, Father, Guardian',
    'guardian_phone': 'e.g. 0712345678; an existing number links siblings to the same parent',
    'guardian_email': 'Optional',
    'guardian_address': 'Optional',
}
IMPORT_SESSION_KEY = 'student_import_rows'

def _import_class_levels():
    """Classes this school may register learners into, in grade order."""
    from .cbc import allowed_grades as _allowed, sort_key
    allowed = set(_allowed(get_current_school()))
    return sorted([c for c in ClassLevel.objects.all() if c.name in allowed], key=lambda c: sort_key(c.name))

@staff_required
def student_import_template(request):
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter
    levels = _import_class_levels()
    workbook = Workbook(); sheet = workbook.active; sheet.title = 'Learners'
    # Compulsory headings carry a trailing * (the importer ignores it).
    sheet.append([c + (' *' if c in IMPORT_REQUIRED_COLUMNS else '') for c in IMPORT_COLUMNS])
    required_fill = PatternFill('solid', fgColor='FDE2E1'); optional_fill = PatternFill('solid', fgColor='E8F5EE')
    for idx, col in enumerate(IMPORT_COLUMNS, start=1):
        cell = sheet.cell(row=1, column=idx)
        cell.font = Font(bold=True, color='B42318' if col in IMPORT_REQUIRED_COLUMNS else '1F2937')
        cell.fill = required_fill if col in IMPORT_REQUIRED_COLUMNS else optional_fill
        cell.alignment = Alignment(vertical='center')
        sheet.column_dimensions[get_column_letter(idx)].width = max(16, len(col) + 6)
    sheet.freeze_panes = 'A2'
    # Treat admission numbers, phones and dates as text so Excel does not strip leading zeros.
    for col in ('admission_number','date_of_birth','admission_date','guardian_phone'):
        letter = get_column_letter(IMPORT_COLUMNS.index(col) + 1)
        for r in range(2, 1002): sheet[f'{letter}{r}'].number_format = '@'
    def dropdown(col, options):
        letter = get_column_letter(IMPORT_COLUMNS.index(col) + 1)
        dv = DataValidation(type='list', formula1=options, allow_blank=True, showErrorMessage=True)
        sheet.add_data_validation(dv); dv.add(f'{letter}2:{letter}1001')
    dropdown('gender', '"F,M,OTHER"')
    dropdown('status', '"ACTIVE,TRANSFERRED,COMPLETED,INACTIVE"')
    guide = workbook.create_sheet('Instructions')
    guide.append(['How to fill this template']); guide['A1'].font = Font(bold=True, size=14)
    guide.append(['Fill learners on the "Learners" sheet, one learner per row, starting from row 2. Do not rename or reorder the headings.'])
    guide.append(['Columns marked * (in red) are compulsory: admission number, first name, last name and class/grade. All other columns are optional.'])
    guide.append([])
    guide.append(['Column', 'Compulsory?', 'What to enter'])
    for c in guide[5]: c.font = Font(bold=True)
    for col in IMPORT_COLUMNS:
        guide.append([col, 'Yes' if col in IMPORT_REQUIRED_COLUMNS else 'No', IMPORT_COLUMN_HELP.get(col, '')])
        if col in IMPORT_REQUIRED_COLUMNS: guide.cell(row=guide.max_row, column=2).font = Font(bold=True, color='B42318')
    guide.append([])
    guide.append(['Classes / grades and streams in your school']); guide.cell(row=guide.max_row, column=1).font = Font(bold=True)
    guide.append(['class_name', 'stream_name options']); 
    for c in guide[guide.max_row]: c.font = Font(bold=True)
    for level in levels:
        guide.append([level.name, ', '.join(s.name for s in level.streams.order_by('name')) or '(no streams)'])
    if not levels:
        guide.append(['No classes set up yet. Add classes/grades in esedu before importing learners.'])
    guide.append([])
    guide.append(['Example row: 2026/001 | Amina | | Kiptoo | 2014-05-14 | F | Grade 7 | A | 2026-01-12 | ACTIVE | Jane Kiptoo | Mother | 0712345678 | | Bomet'])
    guide.column_dimensions['A'].width = 26; guide.column_dimensions['B'].width = 26; guide.column_dimensions['C'].width = 80
    if levels:
        # Class dropdown on the Learners sheet, fed from the list above.
        first = guide.max_row - len(levels) - 1  # row of the first class name
        letter = get_column_letter(IMPORT_COLUMNS.index('class_name') + 1)
        dv = DataValidation(type='list', formula1=f"=Instructions!$A${first}:$A${first + len(levels) - 1}", allow_blank=True, showErrorMessage=True,
                            errorTitle='Unknown class', error='Pick a class/grade from the list.')
        sheet.add_data_validation(dv); dv.add(f'{letter}2:{letter}1001')
    workbook.active = 0
    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = 'attachment; filename="elimusuite_learners_template.xlsx"'
    workbook.save(response); return response

def _parse_import_date(value):
    if not value: return None
    if hasattr(value, 'date'):
        try: return value.date()
        except Exception: pass
    return parse_date(str(value).strip()[:10])

def _clean_header(value):
    return str(value).strip().rstrip('*').strip().lower() if value is not None else ''

def _clean_cell(value):
    if value is None: return ''
    if isinstance(value, float) and value.is_integer(): value = int(value)  # 1001.0 -> 1001
    return str(value).strip()

def _read_student_workbook(upload):
    wb = load_workbook(upload, read_only=True, data_only=True)
    ws = wb['Learners'] if 'Learners' in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None)
    if not header: return [], ['The workbook is empty.']
    headers = [_clean_header(v) for v in header]
    missing = [col for col in IMPORT_REQUIRED_COLUMNS if col not in headers]
    if missing: return [], ['Missing compulsory columns: ' + ', '.join(missing) + '. Download a fresh template and copy your data into it.']
    records=[]
    for line_no, values in enumerate(rows, start=2):
        row={headers[i]: (values[i] if i < len(values) else None) for i in range(len(headers)) if headers[i]}
        if not any(v not in (None, '') for v in row.values()): continue
        records.append((line_no,row))
    return records, []

def _validate_import_rows(records):
    from .cbc import allowed_grades as _allowed
    allowed_grades = _allowed(get_current_school())
    checked=[]; seen_admissions=set()
    for line_no,row in records:
        row_errors=[]
        def val(key): return _clean_cell(row.get(key))
        admission=val('admission_number'); first=val('first_name'); last=val('last_name'); class_name=val('class_name')
        if not admission: row_errors.append('admission_number is required')
        elif Student.objects.filter(admission_number__iexact=admission).exists(): row_errors.append(f'admission number {admission} already exists')
        elif admission.lower() in seen_admissions: row_errors.append(f'admission number {admission} is duplicated in this file')
        if admission: seen_admissions.add(admission.lower())
        if not first: row_errors.append('first_name is required')
        if not last: row_errors.append('last_name is required')
        level=ClassLevel.objects.filter(name__iexact=class_name).first() if class_name else None
        if not class_name: row_errors.append('class_name is required')
        elif not level: row_errors.append(f'class_name "{class_name}" does not match an existing class/grade')
        elif level.name not in allowed_grades:
            row_errors.append(f'class_name "{class_name}" is not available for the configured school type'); level = None
        stream_name=val('stream_name'); stream=None
        if stream_name:
            stream=Stream.objects.filter(class_level=level,name__iexact=stream_name).first() if level else None
            if level and not stream: row_errors.append(f'stream_name "{stream_name}" does not exist under {class_name}')
        dob=_parse_import_date(row.get('date_of_birth')); admitted=_parse_import_date(row.get('admission_date'))
        if val('date_of_birth') and not dob: row_errors.append('date_of_birth must use YYYY-MM-DD')
        if val('admission_date') and not admitted: row_errors.append('admission_date must use YYYY-MM-DD')
        if dob and admitted and dob > admitted: row_errors.append('date_of_birth cannot be after admission_date')
        gender=val('gender').upper()
        gender={'FEMALE':'F','MALE':'M'}.get(gender, gender)
        if gender and gender not in ('F','M','OTHER'): row_errors.append('gender must be F, M, or OTHER')
        status=val('status').upper() or 'ACTIVE'
        if status not in ('ACTIVE','TRANSFERRED','COMPLETED','INACTIVE'): row_errors.append('status must be ACTIVE, TRANSFERRED, COMPLETED, or INACTIVE')
        guardian_phone=val('guardian_phone'); guardian_name=val('guardian_name')
        if guardian_phone and len(guardian_phone) == 9 and guardian_phone[0] in '17': guardian_phone = '0' + guardian_phone  # Excel dropped the leading 0
        if bool(guardian_name) != bool(guardian_phone): row_errors.append('guardian_name and guardian_phone must both be supplied, or both left blank')
        checked.append({'line':line_no,'admission':admission,'first':first,'middle':val('middle_name'),'last':last,
                        'level':level,'level_name':level.name if level else class_name,'stream':stream,'dob':dob,'admitted':admitted,
                        'gender':gender,'status':status,'guardian_name':guardian_name,'guardian_relationship':val('guardian_relationship'),
                        'guardian_phone':guardian_phone,'guardian_email':val('guardian_email'),'guardian_address':val('guardian_address'),'errors':row_errors})
    return checked

def _serialise_import_rows(checked):
    out=[]
    for r in checked:
        d={k:v for k,v in r.items() if k not in ('level','stream','dob','admitted','errors')}
        d.update(level_id=r['level'].pk, stream_id=r['stream'].pk if r['stream'] else None,
                 dob=r['dob'].isoformat() if r['dob'] else None, admitted=r['admitted'].isoformat() if r['admitted'] else None)
        out.append(d)
    return out

@staff_required
def student_import(request):
    preview = None; errors=[]
    if request.method == 'POST' and request.POST.get('confirm_import') == '1':
        rows = request.session.get(IMPORT_SESSION_KEY)
        if not rows:
            messages.error(request, 'Nothing to import — upload the workbook again.')
            return redirect('student_import')
        clashes = [r['admission'] for r in rows if Student.objects.filter(admission_number__iexact=r['admission']).exists()]
        if clashes:
            request.session.pop(IMPORT_SESSION_KEY, None)
            messages.error(request, 'These admission numbers were registered while you were reviewing: ' + ', '.join(clashes[:10]) + '. Upload the workbook again.')
            return redirect('student_import')
        from .forms import find_guardian_by_phone
        try:
            with transaction.atomic():
                for r in rows:
                    student=Student.objects.create(admission_number=r['admission'],first_name=r['first'],middle_name=r['middle'],last_name=r['last'],
                        date_of_birth=parse_date(r['dob']) if r['dob'] else None,gender=r['gender'],class_level_id=r['level_id'],stream_id=r['stream_id'],
                        admission_date=parse_date(r['admitted']) if r['admitted'] else timezone.localdate(),status=r['status'])
                    if r['guardian_name'] and r['guardian_phone']:
                        guardian=find_guardian_by_phone(r['guardian_phone'])  # same phone = same parent (siblings)
                        if not guardian:
                            guardian=Guardian.objects.create(full_name=r['guardian_name'],relationship=r['guardian_relationship'],phone=r['guardian_phone'],email=r['guardian_email'],address=r['guardian_address'])
                        student.guardians.add(guardian)
                    AuditEvent.objects.create(user=request.user,action='IMPORT',model_name='Student',object_reference=student.admission_number,details='Learner imported from Excel workbook')
        except IntegrityError:
            messages.error(request, 'Import stopped because an admission number clashed with an existing learner. Nothing was saved; upload the workbook again.')
            return redirect('student_import')
        request.session.pop(IMPORT_SESSION_KEY, None)
        messages.success(request, f'Successfully imported {len(rows)} learner record(s).')
        return redirect('student_list')
    if request.method == 'POST':
        request.session.pop(IMPORT_SESSION_KEY, None)
        upload = request.FILES.get('workbook')
        if not upload:
            errors.append('Choose an .xlsx Excel workbook first.')
        elif not upload.name.lower().endswith('.xlsx'):
            errors.append('Only .xlsx Excel workbooks are supported. Save your spreadsheet as Excel Workbook (.xlsx).')
        elif upload.size > 10 * 1024 * 1024:
            errors.append('The workbook exceeds the 10 MB upload limit. Split the spreadsheet into smaller files.')
        else:
            try:
                records, workbook_errors = _read_student_workbook(upload)
            except Exception:
                records, workbook_errors = [], ['Unable to read this workbook. Check that it is a valid, uncorrupted .xlsx file and try again.']
            errors.extend(workbook_errors)
            if not workbook_errors:
                checked = _validate_import_rows(records)
                errors.extend([f'Row {r["line"]}: {e}' for r in checked for e in r['errors']])
                preview={'rows':checked,'valid_count':sum(not r['errors'] for r in checked),'invalid_count':sum(bool(r['errors']) for r in checked),'total':len(checked)}
                if checked and not errors:
                    request.session[IMPORT_SESSION_KEY] = _serialise_import_rows(checked)
    return render(request,'school/student_import.html',{'preview':preview,'errors':errors,'columns':IMPORT_COLUMNS,'required_columns':IMPORT_REQUIRED_COLUMNS})

@staff_required
def student_print_admission(request, pk):
    student=get_object_or_404(Student.objects.select_related('class_level','stream').prefetch_related('guardians'),pk=pk)
    profile=get_current_school()
    return render(request,'school/student_admission_print.html',{'student':student,'profile':profile,'printed_on':timezone.localdate()})
