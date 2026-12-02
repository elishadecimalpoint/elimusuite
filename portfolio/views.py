"""CBC portfolios: teachers add photos / PDFs of learners' work, one learner or a whole group at once."""
import os
import uuid
from io import BytesIO

from django import forms
from django.contrib import messages
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from school.access_control import permission_required, request_has_permission
from school.models import ClassLevel, Student, Subject, Guardian, AuditEvent
from school.simple_page import style, DateInput
from .models import PortfolioEntry, PortfolioFile

MAX_FILES = 6
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_PDF_BYTES = 5 * 1024 * 1024
IMAGE_EXT = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp'}


def _students():
    return Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'stream__name', 'last_name')


def prepare_upload(f):
    """Validate one upload; photos are turned upright and shrunk to at most 1600 px (JPEG) to save space.
    Returns (ContentFile, kind, original_name) or raises forms.ValidationError."""
    name = os.path.basename(f.name or 'file')[:150]
    ext = os.path.splitext(name)[1].lower()
    if ext == '.pdf':
        if f.size > MAX_PDF_BYTES:
            raise forms.ValidationError(f'{name} is larger than 5 MB.')
        data = f.read()
        if not data.startswith(b'%PDF'):
            raise forms.ValidationError(f'{name} is not a valid PDF.')
        return ContentFile(data), 'PDF', name
    if ext in IMAGE_EXT:
        if f.size > MAX_IMAGE_BYTES:
            raise forms.ValidationError(f'{name} is larger than 12 MB.')
        from PIL import Image, ImageOps, UnidentifiedImageError
        try:
            img = Image.open(f)
            img = ImageOps.exif_transpose(img)
            if img.mode not in ('RGB', 'L'):
                img = img.convert('RGB')
            img.thumbnail((1600, 1600))
            out = BytesIO()
            img.save(out, 'JPEG', quality=80, optimize=True)
        except (UnidentifiedImageError, OSError, ValueError):
            raise forms.ValidationError(f'{name} could not be read as a picture.')
        return ContentFile(out.getvalue()), 'IMAGE', name
    raise forms.ValidationError(f'{name}: only photos (JPG, PNG, WEBP) and PDF files can be added.')


class EntryForm(forms.Form):
    students = forms.ModelMultipleChoiceField(queryset=Student.objects.none(), widget=forms.CheckboxSelectMultiple, label='Learners')
    subject = forms.ModelChoiceField(queryset=Subject.objects.none(), required=False, label='Learning area')
    strand = forms.CharField(max_length=160, required=False, label='Strand / sub-strand')
    title = forms.CharField(max_length=160, label='Title (e.g. "Model of a water filter")')
    description = forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), required=False, label='What the learner did')
    level = forms.ChoiceField(choices=[('', '— not rated —')] + PortfolioEntry.LEVELS, required=False, label='Competency level')
    teacher_comment = forms.CharField(max_length=300, required=False)
    date = forms.DateField(initial=timezone.localdate, widget=DateInput())
    share_with_parents = forms.BooleanField(required=False, initial=True, label='Parents can see this in the parent portal')

    def __init__(self, *a, students_qs=None, **kw):
        super().__init__(*a, **kw)
        self.fields['students'].queryset = students_qs if students_qs is not None else _students()
        self.fields['subject'].queryset = Subject.objects.order_by('name')
        style(self)
        self.fields['students'].widget.attrs.pop('class', None)


def _save_files(files, entries, user):
    stored = []
    for content, kind, original in files:
        name = default_storage.save(f'portfolio/{timezone.now():%Y/%m}/{uuid.uuid4().hex}{".pdf" if kind == "PDF" else ".jpg"}', content)
        stored.append((name, kind, original, content.size))
    for e in entries:
        for name, kind, original, size in stored:
            PortfolioFile.objects.create(entry=e, file=name, kind=kind, original_name=original, size=size)
    return stored


@permission_required('portfolio.view')
def home(request):
    q = (request.GET.get('q') or '').strip()
    level_id = request.GET.get('class_level') or ''
    subject_id = request.GET.get('subject') or ''
    entries = PortfolioEntry.objects.select_related('student__class_level', 'student__stream', 'subject').prefetch_related('files')
    if level_id.isdigit():
        entries = entries.filter(student__class_level_id=level_id)
    if subject_id.isdigit():
        entries = entries.filter(subject_id=subject_id)
    if q:
        entries = entries.filter(Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q) | Q(student__admission_number__iexact=q) | Q(title__icontains=q))
    learners = _students()
    if level_id.isdigit():
        learners = learners.filter(class_level_id=level_id)
    with_counts = learners.annotate(n=Count('portfolio_entries'))
    return render(request, 'portfolio/home.html', {
        'entries': entries[:60], 'levels': ClassLevel.objects.order_by('name'), 'subjects': Subject.objects.order_by('name'),
        'q': q, 'level_id': level_id, 'subject_id': subject_id, 'can_add': request_has_permission(request, 'portfolio.manage'),
        'total': PortfolioEntry.objects.count(), 'this_month': PortfolioEntry.objects.filter(date__gte=timezone.localdate().replace(day=1)).count(),
        'learners_with': PortfolioEntry.objects.values('student').distinct().count(),
        'without': [s for s in with_counts if s.n == 0][:40] if level_id.isdigit() else [],
    })


@permission_required('portfolio.manage')
def add(request):
    level_id = request.GET.get('class_level') or request.POST.get('class_level') or ''
    pre = request.GET.get('student') or ''
    qs = _students()
    if pre.isdigit() and not level_id:
        st = qs.filter(pk=pre).first()
        level_id = str(st.class_level_id) if st else ''
    if level_id.isdigit():
        qs = qs.filter(class_level_id=level_id)
    form = EntryForm(request.POST or None, students_qs=qs, initial={'students': [pre] if pre.isdigit() else []})
    file_errors = []
    if request.method == 'POST':
        uploads = request.FILES.getlist('files')
        prepared = []
        if len(uploads) > MAX_FILES:
            file_errors.append(f'Add at most {MAX_FILES} files at a time.')
        for f in uploads[:MAX_FILES]:
            try:
                prepared.append(prepare_upload(f))
            except forms.ValidationError as e:
                file_errors.extend(e.messages)
        if form.is_valid() and not file_errors:
            cd = form.cleaned_data
            with transaction.atomic():
                entries = [PortfolioEntry.objects.create(student=s, subject=cd['subject'], strand=cd['strand'], title=cd['title'],
                                                         description=cd['description'], level=cd['level'], teacher_comment=cd['teacher_comment'],
                                                         date=cd['date'], share_with_parents=cd['share_with_parents'], recorded_by=request.user)
                           for s in cd['students']]
                _save_files(prepared, entries, request.user)
                AuditEvent.objects.create(user=request.user, action='PORTFOLIO_ADD', model_name='PortfolioEntry', object_reference=cd['title'][:60],
                                          details=f'{len(entries)} learner(s), {len(prepared)} file(s)')
            messages.success(request, f'Added "{cd["title"]}" to {len(entries)} learner portfolio(s) with {len(prepared)} file(s).')
            if len(entries) == 1:
                return redirect('portfolio_learner', pk=entries[0].student_id)
            return redirect(f"{reverse('portfolio_home')}?class_level={level_id}")
    return render(request, 'portfolio/add.html', {'form': form, 'levels': ClassLevel.objects.order_by('name'), 'level_id': level_id,
                                                  'file_errors': file_errors, 'max_files': MAX_FILES})


def _can_see_learner(request, student):
    if request_has_permission(request, 'portfolio.view'):
        return True
    g = Guardian.objects.filter(user=request.user).first() if request.user.is_authenticated else None
    if g and g.students.filter(pk=student.pk).exists():
        return 'parent'
    if request.user.is_authenticated and Student.objects.filter(user=request.user, pk=student.pk).exists():
        return 'parent'
    return False


def learner(request, pk):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.path}")
    student = get_object_or_404(Student.objects.select_related('class_level', 'stream'), pk=pk)
    access = _can_see_learner(request, student)
    if not access:
        return HttpResponseForbidden('You are not authorised to view this portfolio.')
    entries = PortfolioEntry.objects.filter(student=student).select_related('subject', 'recorded_by').prefetch_related('files')
    if access == 'parent':
        entries = entries.filter(share_with_parents=True)
    by_subject = {}
    for e in entries:
        by_subject.setdefault(e.subject.name if e.subject else 'General', []).append(e)
    return render(request, 'portfolio/learner.html', {'student': student, 'groups': sorted(by_subject.items()), 'count': len(entries),
                                                      'can_add': access is True and request_has_permission(request, 'portfolio.manage'),
                                                      'staff_view': access is True})


def file_view(request, pk):
    if not request.user.is_authenticated:
        raise Http404
    pf = get_object_or_404(PortfolioFile.objects.select_related('entry__student'), pk=pk)
    access = _can_see_learner(request, pf.entry.student)
    if not access or (access == 'parent' and not pf.entry.share_with_parents):
        raise Http404
    if not default_storage.exists(pf.file.name):
        raise Http404
    resp = FileResponse(default_storage.open(pf.file.name, 'rb'), content_type='application/pdf' if pf.kind == 'PDF' else 'image/jpeg')
    resp['Cache-Control'] = 'private, max-age=600'
    resp['X-Content-Type-Options'] = 'nosniff'
    return resp


@permission_required('portfolio.manage')
def delete(request, pk):
    e = get_object_or_404(PortfolioEntry, pk=pk)
    if request.method != 'POST':
        return redirect('portfolio_learner', pk=e.student_id)
    names = list(e.files.values_list('file', flat=True))
    sid = e.student_id
    with transaction.atomic():
        e.delete()
        AuditEvent.objects.create(user=request.user, action='PORTFOLIO_DELETE', model_name='PortfolioEntry', object_reference=e.title[:60], details=f'learner {sid}')
    for n in names:
        if not PortfolioFile.all_objects.filter(file=n).exists():
            try:
                default_storage.delete(n)
            except Exception:
                pass
    messages.success(request, 'Portfolio item removed.')
    return redirect('portfolio_learner', pk=sid)


def pdf(request, pk):
    if not request.user.is_authenticated:
        return redirect('login')
    student = get_object_or_404(Student.objects.select_related('class_level', 'stream'), pk=pk)
    access = _can_see_learner(request, student)
    if not access:
        return HttpResponseForbidden('Not allowed.')
    entries = PortfolioEntry.objects.filter(student=student).select_related('subject').prefetch_related('files').order_by('subject__name', 'date')
    if access == 'parent':
        entries = entries.filter(share_with_parents=True)
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table
    from django.utils.html import escape
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                            title=f'Portfolio — {student.full_name}')
    ss = getSampleStyleSheet()
    school = request.current_school
    story = [Paragraph(escape(school.name if school else 'School'), ss['Title']),
             Paragraph(f'Learner portfolio — {escape(student.full_name)} ({escape(student.admission_number)}), {escape(str(student.class_level))}', ss['Heading2']),
             Spacer(1, 4 * mm)]
    levels = dict(PortfolioEntry.LEVELS)
    for e in entries:
        head = f'<b>{escape(e.title)}</b> — {escape(e.subject.name if e.subject else "General")}' + (f' · {escape(e.strand)}' if e.strand else '')
        story.append(Paragraph(head, ss['Heading4']))
        meta = f'{e.date:%d %b %Y}' + (f' · <b>{e.level}</b> ({levels.get(e.level, "")})' if e.level else '')
        story.append(Paragraph(meta, ss['Normal']))
        if e.description:
            story.append(Paragraph(escape(e.description), ss['Normal']))
        if e.teacher_comment:
            story.append(Paragraph(f'<i>Teacher: {escape(e.teacher_comment)}</i>', ss['Normal']))
        imgs = []
        for f in e.files.all():
            if f.is_image:
                try:
                    with default_storage.open(f.file.name, 'rb') as fh:
                        im = Image(BytesIO(fh.read()))
                    ratio = im.imageHeight / float(im.imageWidth or 1)
                    im.drawWidth, im.drawHeight = 55 * mm, 55 * mm * ratio
                    if im.drawHeight > 70 * mm:
                        im.drawHeight, im.drawWidth = 70 * mm, 70 * mm / ratio
                    imgs.append(im)
                except Exception:
                    continue
            else:
                story.append(Paragraph(f'Attached document: {escape(f.original_name or "PDF")}', ss['Normal']))
        for i in range(0, len(imgs), 3):
            story.append(Table([imgs[i:i + 3]]))
        story.append(Spacer(1, 5 * mm))
    if not entries:
        story.append(Paragraph('No portfolio evidence yet.', ss['Normal']))
    doc.build(story)
    r = HttpResponse(buf.getvalue(), content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="portfolio-{student.admission_number}.pdf"'
    return r
