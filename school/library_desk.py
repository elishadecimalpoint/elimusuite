"""Library barcodes: the scan desk (issue / return by scanning), book labels and borrower cards (Code 128, PDF).

Works with any USB / Bluetooth barcode scanner (it types the code and presses Enter) and with the phone camera
in browsers that support the BarcodeDetector API (Chrome on Android)."""
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from .access_control import permission_required
from .models import BookCopy, Loan, Student, StaffMember, Book, ClassLevel, AuditEvent, LibraryReservation

LOAN_DAYS = 14


def _lookup(code):
    code = (code or '').strip()
    if not code:
        return None, None
    copy = BookCopy.objects.select_related('book').filter(accession_number__iexact=code).first()
    if copy:
        return 'copy', copy
    st = Student.objects.select_related('class_level', 'stream').filter(admission_number__iexact=code).first()
    if st:
        return 'student', st
    sm = StaffMember.objects.filter(staff_number__iexact=code).first()
    if sm:
        return 'staff', sm
    return None, None


def _borrower(request):
    kind, pk = request.session.get('lib_borrower', (None, None))
    if kind == 'student':
        return Student.objects.select_related('class_level', 'stream').filter(pk=pk, status='ACTIVE').first()
    if kind == 'staff':
        return StaffMember.objects.filter(pk=pk, active=True).first()
    return None


def _fine_for(loan, school):
    rate = getattr(school, 'library_fine_per_day', None) or Decimal('0')
    days = max(0, (timezone.localdate() - loan.due_date).days)
    return (rate * days).quantize(Decimal('0.01')), days


def process_scan(code, who, user, school):
    """One scan at the desk. `who` is the current borrower (Student / StaffMember / None).
    Returns (borrower after the scan, message, tone). Used by the web desk and the mobile app."""
    kind, obj = _lookup(code)
    note, tone = '', 'info'
    if kind in ('student', 'staff'):
        if kind == 'student' and obj.status != 'ACTIVE':
            return who, f'{obj.full_name} is not an active learner.', 'error'
        return obj, f'Borrower: {obj.full_name}. Now scan the books.', 'info'
    if kind == 'copy':
        open_loan = Loan.objects.select_related('student', 'staff').filter(copy=obj, returned_at__isnull=True).first()
        if open_loan:
            with transaction.atomic():
                fine, days = _fine_for(open_loan, school)
                open_loan.returned_at, open_loan.fine_amount = timezone.localdate(), fine
                open_loan.save(update_fields=['returned_at', 'fine_amount', 'updated_at'])
                if obj.status == 'BORROWED':
                    obj.status = 'AVAILABLE'
                    obj.save(update_fields=['status', 'updated_at'])
                AuditEvent.objects.create(user=user, action='LIBRARY_RETURN', model_name='Loan', object_reference=str(open_loan.pk), details=f'Scan return {obj.accession_number}; fine={fine}')
            note = f'Returned: {obj.book.title} ({obj.accession_number}) from {open_loan.borrower_name}.' + (f' {days} day(s) late — fine KES {fine:,.2f}.' if days else ' On time.')
            return who, note, ('warning' if days else 'success')
        if not who:
            return who, f'{obj.book.title} ({obj.accession_number}) is in the library. Scan a learner or staff card first to issue it.', 'error'
        if obj.status != 'AVAILABLE':
            return who, f'{obj.accession_number} is marked {obj.get_status_display().lower()} and cannot be issued.', 'error'
        with transaction.atomic():
            loan = Loan.objects.create(copy=obj, student=who if isinstance(who, Student) else None, staff=who if isinstance(who, StaffMember) else None,
                                       issued_at=timezone.localdate(), due_date=timezone.localdate() + timedelta(days=LOAN_DAYS))
            obj.status = 'BORROWED'
            obj.save(update_fields=['status', 'updated_at'])
            if isinstance(who, Student):
                LibraryReservation.objects.filter(book=obj.book, student=who, status='ACTIVE').update(status='FULFILLED')
            AuditEvent.objects.create(user=user, action='LIBRARY_ISSUE', model_name='Loan', object_reference=str(loan.pk), details=f'Scan issue {obj.accession_number} to {loan.borrower_detail}')
        return who, f'Issued: {obj.book.title} ({obj.accession_number}) to {who.full_name}, due {loan.due_date:%a %d %b}.', 'success'
    return who, f'"{(code or "").strip()[:40]}" was not found as a book, learner admission number or staff number.', 'error'


@permission_required('library.manage')
def desk(request):
    school = getattr(request, 'current_school', None)
    log = request.session.get('lib_log', [])
    if request.method == 'POST':
        if request.POST.get('clear'):
            request.session.pop('lib_borrower', None)
            return redirect('library_desk')
        code = request.POST.get('code', '')
        who, note, tone = process_scan(code, _borrower(request), request.user, school)
        if who is None:
            request.session.pop('lib_borrower', None)
        else:
            request.session['lib_borrower'] = ('student' if isinstance(who, Student) else 'staff', who.pk)
        log = ([{'t': timezone.localtime().strftime('%H:%M'), 'msg': note, 'tone': tone}] + log)[:15]
        request.session['lib_log'] = log
        return redirect('library_desk')
    who = _borrower(request)
    current = []
    if who:
        f = {'student': who} if isinstance(who, Student) else {'staff': who}
        current = Loan.objects.filter(returned_at__isnull=True, **f).select_related('copy__book').order_by('due_date')
    return render(request, 'school/library_desk.html', {'who': who, 'is_student': isinstance(who, Student), 'current': current, 'log': log,
                                                        'today': timezone.localdate(), 'loan_days': LOAN_DAYS})


def _pdf_grid(items, title):
    """items: (top line, second line, code). A4, 3 × 8 labels with a Code 128 barcode."""
    from reportlab.graphics.barcode import code128
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(title)
    w, h = A4
    cols, rows, mx, my = 3, 8, 8 * mm, 12 * mm
    lw, lh = (w - 2 * mx) / cols, (h - 2 * my) / rows
    for i, (top, second, code) in enumerate(items):
        if i and i % (cols * rows) == 0:
            c.showPage()
        k = i % (cols * rows)
        x, y = mx + (k % cols) * lw, h - my - (k // cols + 1) * lh
        c.setStrokeColorRGB(.85, .85, .85)
        c.rect(x + 1.5 * mm, y + 1.5 * mm, lw - 3 * mm, lh - 3 * mm)
        c.setFont('Helvetica-Bold', 7.5)
        c.drawCentredString(x + lw / 2, y + lh - 6 * mm, top[:42])
        c.setFont('Helvetica', 7)
        c.drawCentredString(x + lw / 2, y + lh - 9.5 * mm, second[:48])
        bc = code128.Code128(code, barHeight=11 * mm, barWidth=0.30 * mm, humanReadable=True, fontSize=7.5)
        bw = min(bc.width, lw - 8 * mm)
        bc.drawOn(c, x + (lw - bw) / 2, y + 4.5 * mm)
    c.save()
    return buf.getvalue()


@permission_required('library.manage')
def labels(request):
    school = getattr(request, 'current_school', None)
    qs = BookCopy.objects.select_related('book').exclude(status='WITHDRAWN').order_by('book__title', 'accession_number')
    if (request.GET.get('book') or '').isdigit():
        qs = qs.filter(book_id=request.GET['book'])
    if request.GET.get('acc_from'):
        qs = qs.filter(accession_number__gte=request.GET['acc_from'])
    if request.GET.get('acc_to'):
        qs = qs.filter(accession_number__lte=request.GET['acc_to'])
    sname = school.name if school else 'Library'
    pdf = _pdf_grid([(sname, c.book.title, c.accession_number) for c in qs[:2400]], 'Book labels')
    r = HttpResponse(pdf, content_type='application/pdf')
    r['Content-Disposition'] = 'inline; filename="book-labels.pdf"'
    return r


@permission_required('library.manage')
def cards(request):
    school = getattr(request, 'current_school', None)
    sname = (school.name if school else 'School') + ' · Library card'
    items = []
    if request.GET.get('who') == 'staff':
        for s in StaffMember.objects.filter(active=True).exclude(staff_number='').order_by('full_name'):
            items.append((sname, f'{s.full_name} · Staff', s.staff_number))
    else:
        qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'stream__name', 'last_name')
        if (request.GET.get('class_level') or '').isdigit():
            qs = qs.filter(class_level_id=request.GET['class_level'])
        items = [(sname, f'{s.full_name} · {s.class_level} {s.stream.name if s.stream else ""}', s.admission_number) for s in qs[:2400]]
    pdf = _pdf_grid(items, 'Library cards')
    r = HttpResponse(pdf, content_type='application/pdf')
    r['Content-Disposition'] = 'inline; filename="library-cards.pdf"'
    return r


@permission_required('library.manage')
def barcodes_page(request):
    return render(request, 'school/library_barcodes.html', {'books': Book.objects.order_by('title'), 'levels': ClassLevel.objects.order_by('name')})
