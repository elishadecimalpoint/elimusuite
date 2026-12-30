"""Full learner profile (details, documents, comments), alumni, leaving and clearance, optional subjects."""
import csv
import re
from decimal import Decimal

from django.contrib import messages
from django.db.models import Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.funds import fees_balance
from school.access_control import permission_required, request_has_permission
from school.models import AcademicYear, AuditEvent, ClassLevel, SchoolMembership, Student, Subject
from school.simple_page import badge, button, link, page, post_button, style
from . import pdf
from .forms import CommentForm, DocumentForm, LearnerExtraForm, LeavingForm
from .models import LearnerComment, LearnerDocument, LearnerExtra, LeavingRecord, Mention, OptionalEnrolment

TABS = [('details', 'Details'), ('documents', 'Documents'), ('comments', 'Comments'), ('optionals', 'Optional subjects'), ('leaving', 'Leaving')]


def fee_balance(student):
    return Decimal(fees_balance(student))


def _tabbar(student, active):
    url = reverse('learner_profile', args=[student.pk])
    return mark_safe('<div class="d-flex gap-2 flex-wrap mb-3">' + ''.join(
        format_html('<a class="btn btn-sm {}" href="{}?tab={}">{}</a>', 'btn-primary' if k == active else 'btn-soft', url, k, label) for k, label in TABS) + '</div>')


def _csrf(request):
    from django.middleware.csrf import get_token
    return get_token(request)


@permission_required('learnerplus.view')
def learner_profile(request, pk):
    student = get_object_or_404(Student.objects.select_related('class_level', 'stream'), pk=pk)
    can = request_has_permission(request, 'learnerplus.manage')
    tab = request.GET.get('tab', 'details')
    tab = tab if tab in dict(TABS) else 'details'
    extra = LearnerExtra.objects.filter(student=student).first()
    kpis = [('Class', f'{student.class_level.name}{" · " + student.stream.name if student.stream else ""}' if student.class_level else '—'),
            ('Admission no.', student.admission_number), ('UPI / NEMIS', (extra.upi_number if extra and extra.upi_number else '—')), ('Status', student.get_status_display())]
    if request_has_permission(request, 'finance.view'):
        kpis.append(('Fee balance (KES)', f'{fee_balance(student):,.2f}', '#b45309'))
    base = dict(kicker='Learner profile', title=student.full_name, intro=f'{student.admission_number} · {student.class_level or "no class"}', kpis=kpis,
                extra_html=_tabbar(student, tab), actions=[(reverse('student_detail', args=[student.pk]), 'Back to learner record')] + ([(reverse('id_card_pdf') + f'?adm={student.admission_number}&back=1', 'ID card (PDF)', 'btn btn-soft btn-sm', True)] if request_has_permission(request, 'gate.view') else []))
    here = f'{request.path}?tab={tab}'
    if tab == 'details':
        form = style(LearnerExtraForm(request.POST or None, instance=extra)) if can else None
        if request.method == 'POST' and can and form.is_valid():
            obj = form.save(commit=False)
            obj.student = student
            obj.save()
            messages.success(request, 'Learner details saved.')
            return redirect(here)
        rows = [['Full name', student.full_name], ['Date of birth', f'{student.date_of_birth:%d %b %Y}' if student.date_of_birth else '—'], ['Gender', student.get_gender_display() if student.gender else '—'],
                ['Admission date', f'{student.admission_date:%d %b %Y}' if student.admission_date else '—']]
        if extra:
            rows += [[f.verbose_name.capitalize() if not f.verbose_name[0].isupper() else f.verbose_name, getattr(extra, f'get_{f.name}_display')() if f.choices else (getattr(extra, f.name) or '—')]
                     for f in LearnerExtra._meta.fields if f.name in LearnerExtraForm.Meta.fields]
        guardians = [[g.full_name, g.relationship if hasattr(g, 'relationship') else '', g.phone] for g in student.guardians.all()]
        return page(request, **base, nav=None, tables=[{'title': 'Details', 'headers': ['', ''], 'rows': rows}, {'title': 'Parents and guardians', 'headers': ['Name', 'Relationship', 'Phone'], 'rows': guardians, 'empty': 'No guardians recorded.'}],
                    form=form, form_title='Edit extra details', form_submit='Save details')
    if tab == 'documents':
        form = style(DocumentForm(request.POST or None, request.FILES or None)) if can else None
        if request.method == 'POST' and can and form.is_valid():
            d = form.save(commit=False)
            d.student, d.uploaded_by = student, request.user
            d.save()
            messages.success(request, 'Document uploaded.')
            return redirect(here)
        csrf = _csrf(request)
        rows = [[link(reverse('learner_doc', args=[d.pk]), d.title), d.get_category_display(), f'{d.created_at:%d %b %Y}', d.uploaded_by.get_username() if d.uploaded_by else '—',
                 post_button(reverse('learner_doc_delete', args=[d.pk]), 'Delete', csrf, 'btn btn-sm btn-outline-danger', confirm='Delete this document?') if can else ''] for d in student.documents.all()]
        return page(request, **base, tables=[{'title': 'Documents', 'headers': ['Document', 'Type', 'Added', 'By', ''], 'rows': rows, 'empty': 'No documents yet. Upload the birth certificate, transfer letter or medical records.'}],
                    form=form, form_title='Upload a document', form_submit='Upload', multipart=True)
    if tab == 'comments':
        form = style(CommentForm(request.POST or None)) if can else None
        if request.method == 'POST' and can and form.is_valid():
            c = form.save(commit=False)
            c.student, c.author = student, request.user
            c.save()
            names = set(re.findall(r'@([\w.@+-]+)', c.body))
            if names:
                for m in SchoolMembership.objects.filter(school=request.current_school, user__username__in=names, is_active=True).select_related('user'):
                    Mention.objects.create(comment=c, user=m.user)
            messages.success(request, 'Comment added.')
            return redirect(here)
        rows = [[f'{c.created_at:%d %b %Y %H:%M}', c.author.get_username() if c.author else '—', c.body] for c in student.comments.select_related('author')]
        return page(request, **base, tables=[{'title': 'Comments', 'headers': ['When', 'By', 'Comment'], 'rows': rows, 'empty': 'No comments yet.'}],
                    form=form, form_title='New comment', form_submit='Post comment')
    if tab == 'optionals':
        rows = [[e.subject.name, str(e.academic_year)] for e in student.optional_subjects.select_related('subject', 'academic_year')]
        acts = base['actions'] + ([(reverse('optional_subjects'), 'Enrol learners in optional subjects')] if request_has_permission(request, 'optionals.manage') else [])
        return page(request, **{**base, 'actions': acts}, tables=[{'title': 'Optional subjects', 'headers': ['Subject', 'Academic year'], 'rows': rows, 'empty': 'Not enrolled in any optional subject.'}])
    rows = [[link(reverse('leaving_edit', args=[r.pk]), f'{r.leaving_date:%d %b %Y}'), r.get_reason_display(), r.destination or '—', badge(r.get_status_display(), 'ok' if r.status == 'ISSUED' else 'warn')]
            for r in student.leaving_records.all()]
    acts = base['actions'] + ([(reverse('leaving_start', args=[student.pk]), 'Start leaving and clearance', 'btn btn-primary btn-sm')] if request_has_permission(request, 'leaving.manage') and student.status == 'ACTIVE' else [])
    return page(request, **{**base, 'actions': acts}, tables=[{'title': 'Leaving', 'headers': ['Date', 'Reason', 'Going to', 'Certificate'], 'rows': rows, 'empty': 'This learner has not left the school.'}])


@permission_required('learnerplus.view')
def learner_doc(request, pk):
    doc = get_object_or_404(LearnerDocument, pk=pk)
    try:
        fh = doc.file.open('rb')
    except (FileNotFoundError, ValueError):
        raise Http404
    resp = FileResponse(fh, as_attachment=True, filename=doc.file.name.rsplit('/', 1)[-1].split('_', 1)[-1])
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, no-store'
    return resp


@permission_required('learnerplus.manage')
def learner_doc_delete(request, pk):
    doc = get_object_or_404(LearnerDocument, pk=pk)
    student = doc.student
    if request.method == 'POST':
        doc.file.delete(save=False)
        doc.delete()
        messages.success(request, 'Document deleted.')
    return redirect(f"{reverse('learner_profile', args=[student.pk])}?tab=documents")


@permission_required('learnerplus.view')
def my_mentions(request):
    items = list(Mention.objects.filter(user=request.user).select_related('comment__student', 'comment__author')[:100])
    rows = [[f'{m.created_at:%d %b %H:%M}', m.comment.author.get_username() if m.comment.author else '—', link(f"{reverse('learner_profile', args=[m.comment.student_id])}?tab=comments", m.comment.student.full_name),
             m.comment.body[:140], badge('New', 'info') if not m.seen else ''] for m in items]
    Mention.objects.filter(user=request.user, seen=False).update(seen=True)
    return page(request, kicker='People', title='Comments that mention me', intro='Colleagues tag you with @username in a learner comment.', table={'headers': ['When', 'From', 'Learner', 'Comment', ''], 'rows': rows, 'empty': 'Nobody has mentioned you yet.'})


@permission_required('students.view')
def alumni(request):
    q = request.GET.get('q', '').strip()
    year = request.GET.get('year', '')
    qs = Student.objects.filter(status='COMPLETED').select_related('class_level').order_by('-class_level__name', 'last_name', 'first_name')
    if year.isdigit():
        qs = qs.filter(class_level__name=f'Class of {year}')
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(admission_number__icontains=q))
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="alumni.csv"'
        w = csv.writer(resp)
        w.writerow(['Admission no.', 'Name', 'Class of', 'Guardian', 'Phone'])
        for s in qs:
            g = s.guardians.first()
            w.writerow([s.admission_number, s.full_name, s.class_level.name if s.class_level else '', g.full_name if g else '', g.phone if g else ''])
        return resp
    years = sorted({c.name[9:] for c in ClassLevel.objects.filter(name__startswith='Class of ')}, reverse=True)
    rows = []
    for s in qs[:500]:
        g = s.guardians.first()
        rows.append([link(reverse('learner_profile', args=[s.pk]), s.full_name) if request_has_permission(request, 'learnerplus.view') else s.full_name, s.admission_number,
                     s.class_level.name if s.class_level else '—', g.phone if g else '—'])
    chips = mark_safe(''.join(format_html('<a class="btn btn-sm {}" href="?year={}">{}</a> ', 'btn-primary' if y == year else 'btn-soft', y, y) for y in years))
    return page(request, kicker='People', title='Alumni', intro='Learners who have completed school. Promoting the senior-most class places them in "Class of <year>".', kpis=[('Alumni', qs.count())],
                extra_html=format_html('<form class="d-flex gap-2 mb-3" method="get"><input class="form-control" style="max-width:280px" name="q" value="{}" placeholder="Search name or admission number"><button class="btn btn-soft">Search</button> {}</form><div class="mb-3">{}</div>',
                                       q, mark_safe('<a class="btn btn-soft" href="?export=csv">Export CSV</a>'), chips),
                table={'headers': ['Name', 'Admission no.', 'Class of', 'Guardian phone'], 'rows': rows, 'empty': 'No alumni yet.'})


# ---------------------------------------------------------------- leaving and clearance
@permission_required('leaving.manage')
def leaving_list(request):
    rows = [[link(reverse('leaving_edit', args=[r.pk]), r.student.full_name), r.student.admission_number, f'{r.leaving_date:%d %b %Y}', r.get_reason_display(), r.certificate_number or '—',
             badge(r.get_status_display(), 'ok' if r.status == 'ISSUED' else 'warn')] for r in LeavingRecord.objects.select_related('student')[:300]]
    return page(request, kicker='People', title='Leaving and clearance', intro='Clear a learner (library, fees, school property, boarding), then issue the leaving certificate. Start from the learner\'s profile.',
                table={'headers': ['Learner', 'Adm. no.', 'Leaving date', 'Reason', 'Certificate no.', 'Status'], 'rows': rows, 'empty': 'No leaving records yet.'})


@permission_required('leaving.manage')
def leaving_start(request, pk):
    student = get_object_or_404(Student, pk=pk, status='ACTIVE')
    rec = LeavingRecord.objects.filter(student=student, status='DRAFT').first() or LeavingRecord.objects.create(student=student)
    return redirect('leaving_edit', pk=rec.pk)


@permission_required('leaving.manage')
def leaving_edit(request, pk):
    rec = get_object_or_404(LeavingRecord.objects.select_related('student__class_level'), pk=pk)
    s = rec.student
    locked = rec.status == 'ISSUED'
    form = None if locked else style(LeavingForm(request.POST or None, instance=rec))
    if request.method == 'POST' and not locked:
        if request.POST.get('action') == 'issue':
            f = LeavingForm(request.POST, instance=rec)
            if f.is_valid():
                obj = f.save()
                if not obj.cleared:
                    messages.error(request, 'Tick every clearance item before issuing the certificate.')
                    return redirect('leaving_edit', pk=rec.pk)
                year = timezone.localdate().year
                seq = LeavingRecord.objects.filter(status='ISSUED', issued_on__year=year).count() + 1
                obj.certificate_number, obj.status, obj.issued_by, obj.issued_on = f'LC/{year}/{seq:04d}', 'ISSUED', request.user, timezone.localdate()
                obj.save()
                s.status = {'COMPLETED': 'COMPLETED', 'TRANSFER': 'TRANSFERRED'}.get(obj.reason, 'INACTIVE')
                s.save(update_fields=['status', 'updated_at'])
                AuditEvent.objects.create(user=request.user, action='UPDATE', model_name='Student', object_reference=s.admission_number, details=f'Leaving certificate {obj.certificate_number} issued ({obj.get_reason_display()})')
                messages.success(request, f'Certificate {obj.certificate_number} issued. The learner is now marked {s.get_status_display()}.')
                return redirect('leaving_edit', pk=rec.pk)
        elif form.is_valid():
            form.save()
            messages.success(request, 'Saved.')
            return redirect('leaving_edit', pk=rec.pk)
    balance = fee_balance(s)
    books = s.library_loans.filter(returned_at__isnull=True).count()
    csrf = _csrf(request)
    hints = format_html('<div class="es-card es-card-body mb-3"><b>System check</b><br>Fee balance: <b>KES {}</b> {}<br>Library books not returned: <b>{}</b> {}</div>',
                        f'{balance:,.2f}', badge('owing', 'bad') if balance > 0 else badge('clear', 'ok'), books, badge('on loan', 'bad') if books else badge('clear', 'ok'))
    side = hints
    if not locked:
        side = side + format_html('<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><input type="hidden" name="action" value="issue">'
                                  '<p class="small text-muted mb-2">Issuing the certificate marks the learner as left and cannot be undone here. Save your changes first if you edited the form.</p>'
                                  '<button class="btn btn-primary w-100" onclick="return confirm(\'Issue the leaving certificate and mark this learner as left?\')">Issue leaving certificate</button></form>', csrf)
    acts = [(reverse('learner_profile', args=[s.pk]) + '?tab=leaving', 'Back to profile')]
    if locked:
        acts.append((reverse('leaving_certificate', args=[rec.pk]), 'Print leaving certificate (PDF)', 'btn btn-primary btn-sm', True))
    return page(request, kicker='Leaving and clearance', title=s.full_name, intro=f'{s.admission_number} · {s.class_level or "no class"}' + (f' · Certificate {rec.certificate_number}' if locked else ''),
                form=form, form_title='Clearance details', form_submit='Save', side_html=side, actions=acts,
                table=None if not locked else {'headers': ['Reason', 'Left on', 'Going to', 'Conduct'], 'rows': [[rec.get_reason_display(), f'{rec.leaving_date:%d %b %Y}', rec.destination or '—', rec.conduct or '—']]})


@permission_required('leaving.manage')
def leaving_certificate(request, pk):
    rec = get_object_or_404(LeavingRecord.objects.select_related('student__class_level'), pk=pk, status='ISSUED')
    resp = HttpResponse(pdf.leaving_certificate(rec, request.current_school), content_type='application/pdf')
    resp['Content-Disposition'] = f'inline; filename="leaving-certificate-{rec.certificate_number.replace("/", "-")}.pdf"'
    return resp


# ---------------------------------------------------------------- optional subjects
@permission_required('optionals.manage')
def optional_subjects(request):
    years = list(AcademicYear.objects.order_by('-start_date'))
    classes = list(ClassLevel.objects.order_by('name'))
    subjects = list(Subject.objects.order_by('name'))
    g = request.POST if request.method == 'POST' else request.GET
    cl = ClassLevel.objects.filter(pk=g.get('class') or 0).first()
    sub = Subject.objects.filter(pk=g.get('subject') or 0).first()
    year = AcademicYear.objects.filter(pk=g.get('year') or 0).first() or next((y for y in years if y.is_current), years[0] if years else None)
    learners = list(Student.objects.filter(class_level=cl, status='ACTIVE').order_by('last_name', 'first_name')) if cl else []
    ready = bool(cl and sub and year)
    if request.method == 'POST' and ready:
        chosen = {int(x) for x in request.POST.getlist('learner') if x.isdigit()} & {s.pk for s in learners}
        OptionalEnrolment.objects.filter(subject=sub, academic_year=year, student__in=learners).exclude(student_id__in=chosen).delete()
        for sid in chosen:
            OptionalEnrolment.objects.get_or_create(student_id=sid, subject=sub, academic_year=year)
        messages.success(request, f'{len(chosen)} learner(s) enrolled in {sub.name} for {year}.')
        return redirect(f"{request.path}?class={cl.pk}&subject={sub.pk}&year={year.pk}")
    enrolled = set(OptionalEnrolment.objects.filter(subject=sub, academic_year=year).values_list('student_id', flat=True)) if ready else set()
    sel = lambda items, cur, label: format_html('<select class="form-select" name="{}">{}</select>', label, mark_safe(''.join(format_html('<option value="{}" {}>{}</option>', i.pk, 'selected' if cur and cur.pk == i.pk else '', i) for i in items)))
    picker = format_html('<form method="get" class="row g-2 mb-3"><div class="col-md-3">{}</div><div class="col-md-3">{}</div><div class="col-md-3">{}</div><div class="col-auto"><button class="btn btn-soft">Show learners</button></div></form>',
                         sel(classes, cl, 'class'), sel(subjects, sub, 'subject'), sel(years, year, 'year'))
    body = ''
    if ready:
        boxes = ''.join(format_html('<label class="d-block py-1"><input class="form-check-input me-2" type="checkbox" name="learner" value="{}" {}>{} <span class="text-muted">{}</span></label>', s.pk, 'checked' if s.pk in enrolled else '', s.full_name, s.admission_number) for s in learners)
        body = format_html('<form method="post" class="es-card es-card-body">{}<input type="hidden" name="csrfmiddlewaretoken" value="{}"><input type="hidden" name="class" value="{}"><input type="hidden" name="subject" value="{}"><input type="hidden" name="year" value="{}">{}<button class="btn btn-primary mt-3">Save enrolment</button></form>',
                           mark_safe(''), _csrf(request), cl.pk, sub.pk, year.pk, mark_safe(boxes or '<p class="text-muted">No active learners in this class.</p>'))
    return page(request, kicker='Teaching', title='Optional subjects', intro='Choose a class and a subject, then tick the learners who take it this year.', extra_html=picker, after_html=body)
