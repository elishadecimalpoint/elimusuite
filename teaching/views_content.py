"""Comment bank, learner badges and packaged lessons."""
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.http import JsonResponse, HttpResponseForbidden
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, linebreaks
from django.utils.safestring import mark_safe

from academics.models import ReportCard
from school.access_control import permission_required, request_has_permission
from school.models import Student, ClassLevel, Guardian
from school.portal_services import send_sms
from school.simple_page import page, style, badge, link, button, post_button
from .models import BankComment, Badge, BadgeAward, PackagedLesson, PackagedLessonItem, LessonProgress

CB_NAV = [('comment_bank', 'Comment bank')]
BADGE_NAV = [('badges_home', 'Badges'), ('badge_award', 'Award badges'), ('badge_awards', 'Recent awards')]
LESSON_NAV = [('packaged_lessons', 'Packaged lessons')]
PORTAL_NAV = [('portal_lessons', 'My lessons'), ('portal_badges', 'Badges')]

STARTERS = [
    ('CLASS_TEACHER', 'EE', '{name} has had an outstanding term. {he} consistently exceeds expectations and is a role model to classmates. Keep soaring!'),
    ('CLASS_TEACHER', 'EE', 'Excellent work, {name}. {his} dedication and curiosity show in every learning area. Continue challenging {him}self.'),
    ('CLASS_TEACHER', 'ME', '{name} is meeting expectations in most learning areas. With a little more practice {he} can reach even higher.'),
    ('CLASS_TEACHER', 'ME', 'A good, steady term from {name}. {he} participates well and completes tasks on time. Keep it up.'),
    ('CLASS_TEACHER', 'AE', '{name} is approaching expectations. Regular revision at home and asking questions in class will help {him} improve.'),
    ('CLASS_TEACHER', 'AE', '{name} shows potential but needs to be more consistent. Please support {him} with daily reading and homework.'),
    ('CLASS_TEACHER', 'BE', '{name} needs extra support to reach the expected level. We recommend regular meetings with the class teacher to plan help.'),
    ('CLASS_TEACHER', 'BE', '{name} finds some concepts difficult. With patience, extra practice and encouragement {he} can make progress.'),
    ('CLASS_TEACHER', 'ANY', '{name} is polite, respectful and gets along well with others. {he} is a valued member of the class.'),
    ('HEAD_TEACHER', 'EE', 'Congratulations {name} on an excellent performance. Keep up the great work.'),
    ('HEAD_TEACHER', 'ME', 'A commendable effort, {name}. Continue working hard and aim higher next term.'),
    ('HEAD_TEACHER', 'AE', 'Work harder, {name}. We believe you can improve with consistent effort.'),
    ('HEAD_TEACHER', 'BE', 'We shall work with {name} and the family to improve performance next term.'),
    ('LEARNING_AREA', 'EE', '{name} demonstrates a deep understanding of the concepts and applies them confidently.'),
    ('LEARNING_AREA', 'ME', '{name} understands the key concepts and applies them well in most tasks.'),
    ('LEARNING_AREA', 'AE', '{name} is beginning to grasp the concepts but needs more practice.'),
    ('LEARNING_AREA', 'BE', '{name} needs support with the basic concepts. Regular practice is recommended.'),
]

DEFAULT_BADGES = [('Star of the term', '🌟', 'ACADEMIC', 'Outstanding academic performance'), ('Most improved', '📈', 'ACADEMIC', 'Greatest improvement this term'),
                  ('Perfect attendance', '📅', 'ATTENDANCE', 'No absences this term'), ('Helpful friend', '🤝', 'CHARACTER', 'Kind and helpful to others'),
                  ('Honesty', '💎', 'CHARACTER', 'Showed great honesty'), ('Team player', '🏆', 'SPORT', 'Excellent in sports or clubs'),
                  ('Leader', '🧭', 'LEADERSHIP', 'Shows initiative and leadership'), ('Reading champion', '📚', 'ACADEMIC', 'Reads widely and regularly')]


# ================================================================== comment bank
class CommentForm(forms.ModelForm):
    class Meta:
        model = BankComment
        fields = ['kind', 'band', 'subject', 'text', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['text'].widget = forms.Textarea(attrs={'rows': 3})
        style(self)


@permission_required('reportcards.view')
def comment_bank(request):
    can = request_has_permission(request, 'reportcards.edit')
    edit = BankComment.objects.filter(pk=request.GET.get('edit') or 0).first() if can else None
    form = CommentForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can:
        action = request.POST.get('action')
        if action == 'starters':
            have = set(BankComment.objects.values_list('text', flat=True))
            new = [BankComment(kind=k, band=b, text=t, created_by=request.user, school=request.current_school) for k, b, t in STARTERS if t not in have]
            BankComment.objects.bulk_create(new)
            messages.success(request, f'{len(new)} starter comments added.')
            return redirect('comment_bank')
        if action == 'delete':
            BankComment.objects.filter(pk=request.POST.get('pk')).delete()
            return redirect('comment_bank')
        if form.is_valid():
            c = form.save(commit=False)
            if not c.pk:
                c.created_by = request.user
            c.save()
            messages.success(request, 'Comment saved.')
            return redirect('comment_bank')
    kind = request.GET.get('kind') or ''
    qs = BankComment.objects.select_related('subject')
    if kind in dict(BankComment.KIND):
        qs = qs.filter(kind=kind)
    csrf = get_token(request)
    rows = [[c.get_kind_display(), c.get_band_display(), c.subject.name if c.subject_id else '—', c.text, badge('Active', 'ok') if c.active else badge('Hidden'),
             mark_safe(button(f'?edit={c.pk}', 'Edit') + ' ' + post_button('', 'Delete', csrf, confirm='Delete this comment?', fields={'action': 'delete', 'pk': c.pk})) if can else ''] for c in qs]
    starter = ''
    if can:
        starter = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body small">New to the comment bank? <form method="post" class="d-inline">{"<input type=hidden name=csrfmiddlewaretoken value=" + csrf + ">"}<input type="hidden" name="action" value="starters"><button class="btn btn-soft btn-sm">Add starter comments</button></form> '
                            'Placeholders such as {name}, {he}, {his} and {him} are filled in for each learner.</div></div>')
    filt = ' '.join(f'<a class="btn btn-sm {"btn-primary" if kind == k else "btn-soft"}" href="?kind={k}">{lab}</a>' for k, lab in [('', 'All')] + list(BankComment.KIND))
    return page(request, kicker='Report cards', title='Comment bank', intro='Reusable remarks for report cards. On a report card, pick a comment from the bank and edit it before saving.', nav=CB_NAV, active='comment_bank',
                side_html=starter, extra_html=mark_safe(f'<div class="d-flex gap-2 flex-wrap mb-3">{filt}</div>'),
                table={'headers': ['For', 'Performance', 'Subject', 'Comment', '', ''], 'rows': rows, 'empty': 'No comments yet.'},
                form=form, form_title='Edit comment' if edit else 'Add a comment', form_submit='Save comment')


@permission_required('reportcards.view')
def comment_bank_suggest(request):
    card = get_object_or_404(ReportCard.objects.select_related('student'), pk=request.GET.get('card') or 0)
    kind = request.GET.get('kind') or 'CLASS_TEACHER'
    qs = BankComment.objects.filter(active=True, kind=kind)
    if request.GET.get('subject', '').isdigit():
        qs = qs.filter(subject_id=request.GET['subject']) | qs.filter(subject__isnull=True)
    return JsonResponse({'comments': [{'id': c.pk, 'band': c.band, 'text': c.fill(card.student)} for c in qs.order_by('band', 'text')]})


# ================================================================== badges
class BadgeForm(forms.ModelForm):
    class Meta:
        model = Badge
        fields = ['name', 'emoji', 'category', 'description', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


@permission_required('badges.view')
def badges_home(request):
    can = request_has_permission(request, 'badges.manage')
    edit = Badge.objects.filter(pk=request.GET.get('edit') or 0).first() if can else None
    form = BadgeForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can:
        if request.POST.get('action') == 'defaults':
            have = set(Badge.objects.values_list('name', flat=True))
            Badge.objects.bulk_create([Badge(name=n, emoji=e, category=c, description=d, school=request.current_school) for n, e, c, d in DEFAULT_BADGES if n not in have])
            return redirect('badges_home')
        if form.is_valid():
            form.save()
            messages.success(request, 'Badge saved.')
            return redirect('badges_home')
    csrf = get_token(request)
    rows = [[f'{b.emoji} {b.name}', b.get_category_display(), b.description or '—', b.awards.count(), badge('Active', 'ok') if b.active else badge('Hidden'), button(f'?edit={b.pk}', 'Edit') if can else '']
            for b in Badge.objects.annotate(n=Count('awards'))]
    side = ''
    if can and not Badge.objects.exists():
        side = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body small">Start quickly with eight ready-made badges. <form method="post" class="mt-2"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="action" value="defaults"><button class="btn btn-soft btn-sm">Add starter badges</button></form></div></div>')
    return page(request, kicker='Results', title='Badges', intro='Recognise effort and character, not only marks. Learners and parents see badges in the portal.', nav=BADGE_NAV, active='badges_home', side_html=side,
                table={'headers': ['Badge', 'Category', 'What it recognises', 'Awarded', '', ''], 'rows': rows, 'numeric': {3}, 'empty': 'No badges yet.'},
                form=form, form_title='Edit badge' if edit else 'New badge', form_submit='Save badge')


@permission_required('badges.manage')
def badge_award(request):
    class_level = ClassLevel.objects.filter(pk=request.GET.get('class') or request.POST.get('class') or 0).first()
    badges = list(Badge.objects.filter(active=True))
    students = list(Student.objects.filter(status='ACTIVE', class_level=class_level).order_by('last_name', 'first_name')) if class_level else []
    if request.method == 'POST' and class_level:
        b = next((x for x in badges if str(x.pk) == request.POST.get('badge')), None)
        chosen = [s for s in students if str(s.pk) in request.POST.getlist('students')]
        if not b or not chosen:
            messages.error(request, 'Choose a badge and at least one learner.')
        else:
            reason = (request.POST.get('reason') or '')[:240]
            for s in chosen:
                BadgeAward.objects.create(badge=b, student=s, awarded_by=request.user, reason=reason)
                if request.POST.get('notify'):
                    g = s.guardians.exclude(phone='').first()
                    if g:
                        send_sms(recipient=g.phone.strip(), user=request.user, message=f'{request.current_school.name}: {s.first_name} earned the "{b.name}" badge{": " + reason if reason else ""}. Well done!'[:480])
            messages.success(request, f'{b.emoji} {b.name} awarded to {len(chosen)} learner(s).')
            return redirect(f"{reverse('badge_award')}?class={class_level.pk}")
    class_opts = ''.join(f'<option value="{c.pk}" {"selected" if class_level and c.pk == class_level.pk else ""}>{escape(c.name)}</option>' for c in ClassLevel.objects.order_by('name'))
    html = f'<form method="get" class="es-card es-card-body d-flex gap-2 align-items-end mb-3"><div><label class="small d-block">Class</label><select name="class" class="form-select form-select-sm" onchange="this.form.submit()"><option value="">Choose…</option>{class_opts}</select></div></form>'
    if class_level:
        brow = ''.join(f'<option value="{b.pk}">{escape(str(b))}</option>' for b in badges)
        srows = ''.join(f'<label class="d-block"><input type="checkbox" name="students" value="{s.pk}"> {escape(s.full_name)} <span class="text-muted small">{escape(s.admission_number)}</span></label>' for s in students)
        html += (f'<form method="post" class="es-card"><div class="es-card-body d-grid gap-2"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}"><input type="hidden" name="class" value="{class_level.pk}">'
                 f'<div class="row g-2"><div class="col-md-4"><label class="form-label small fw-semibold">Badge</label><select name="badge" class="form-select">{brow}</select></div>'
                 f'<div class="col-md-8"><label class="form-label small fw-semibold">Reason (optional)</label><input name="reason" class="form-control" maxlength="240"></div></div>'
                 f'<div style="max-height:320px;overflow:auto" class="border rounded p-2">{srows or "No learners in this class."}</div>'
                 '<label class="small"><input type="checkbox" name="notify" value="1"> SMS the parent</label><div><button class="btn btn-primary">Award badge</button></div></div></form>')
    return page(request, kicker='Results', title='Award badges', nav=BADGE_NAV, active='badge_award', extra_html=mark_safe(html))


@permission_required('badges.view')
def badge_awards(request):
    qs = BadgeAward.objects.select_related('badge', 'student', 'student__class_level', 'awarded_by')[:300]
    rows = [[a.date.strftime('%d %b %Y'), a.student.full_name, str(a.student.class_level), f'{a.badge.emoji} {a.badge.name}', a.reason or '—', a.awarded_by.get_username() if a.awarded_by else '—'] for a in qs]
    return page(request, kicker='Results', title='Recent badge awards', nav=BADGE_NAV, active='badge_awards', table={'headers': ['Date', 'Learner', 'Class', 'Badge', 'Reason', 'Awarded by'], 'rows': rows, 'empty': 'No badges awarded yet.'})


@permission_required('portal.view')
def portal_badges(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    students = guardian.students.all() if guardian else Student.objects.filter(user=request.user)
    rows = [[a.date.strftime('%d %b %Y'), a.student.first_name, f'{a.badge.emoji} {a.badge.name}', a.reason or '—'] for a in BadgeAward.objects.filter(student__in=students).select_related('badge', 'student')]
    return page(request, kicker='Portal', title='Badges earned', nav=PORTAL_NAV, active='portal_badges', table={'headers': ['Date', 'Learner', 'Badge', 'Why'], 'rows': rows, 'empty': 'No badges yet. Keep up the good work!'})


# ================================================================== packaged lessons
class LessonForm(forms.ModelForm):
    class Meta:
        model = PackagedLesson
        fields = ['title', 'subject', 'class_level', 'summary', 'objectives']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


class ItemForm(forms.ModelForm):
    class Meta:
        model = PackagedLessonItem
        fields = ['kind', 'title', 'body', 'url']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['body'].widget.attrs['rows'] = 4
        style(self)

    def clean(self):
        d = super().clean()
        if d.get('kind') in ('VIDEO', 'LINK') and not d.get('url'):
            self.add_error('url', 'Add the link for this item.')
        if d.get('url') and not d['url'].lower().startswith('https://'):
            self.add_error('url', 'Only secure (https) links are allowed.')
        if d.get('kind') in ('NOTES', 'ACTIVITY', 'REVIEW') and not (d.get('body') or '').strip():
            self.add_error('body', 'Write the content for this item.')
        return d


@permission_required('learning.view')
def packaged_lessons(request):
    can = request_has_permission(request, 'learning.manage')
    form = LessonForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        l = form.save(commit=False)
        l.created_by = request.user
        l.save()
        messages.success(request, 'Lesson created. Add its content, then publish it.')
        return redirect('packaged_lesson', pk=l.pk)
    rows = []
    for l in PackagedLesson.objects.select_related('subject', 'class_level'):
        class_size = Student.objects.filter(class_level=l.class_level, status='ACTIVE').count()
        rows.append([link(reverse('packaged_lesson', args=[l.pk]), l.title), l.subject.name, str(l.class_level), l.items.count(), f'{l.progress.count()} / {class_size}',
                     badge('Published', 'ok') if l.status == 'PUBLISHED' else badge('Draft')])
    return page(request, kicker='Teaching', title='Packaged lessons', intro='Ready-to-learn lessons for learners: notes, activities, videos and check-your-understanding questions in one place. Learners open them in their portal.',
                nav=LESSON_NAV, active='packaged_lessons', table={'headers': ['Lesson', 'Subject', 'Class', 'Parts', 'Completed', 'Status'], 'rows': rows, 'numeric': {3}, 'empty': 'No packaged lessons yet.'},
                form=form, form_title='New lesson', form_submit='Create lesson')


def _render_item(i):
    body = linebreaks(escape(i.body)) if i.body else ''
    url = f'<p><a href="{escape(i.url)}" target="_blank" rel="noopener noreferrer">{escape(i.url)}</a></p>' if i.url and i.url.lower().startswith('https://') else ''
    return mark_safe(f'<div class="mb-1"><span class="small text-muted">{i.get_kind_display()}</span></div>{body}{url}')


@permission_required('learning.view')
def packaged_lesson(request, pk):
    l = get_object_or_404(PackagedLesson.objects.select_related('subject', 'class_level'), pk=pk)
    can = request_has_permission(request, 'learning.manage')
    form = ItemForm(request.POST or None) if can else None
    if request.method == 'POST' and can:
        action = request.POST.get('action')
        if action in ('publish', 'unpublish'):
            if action == 'publish' and not l.items.exists():
                messages.error(request, 'Add at least one part before publishing.')
            else:
                l.status = 'PUBLISHED' if action == 'publish' else 'DRAFT'
                l.save(update_fields=['status', 'updated_at'])
            return redirect('packaged_lesson', pk=l.pk)
        if action == 'delete_item':
            l.items.filter(pk=request.POST.get('item')).delete()
            return redirect('packaged_lesson', pk=l.pk)
        if action == 'delete':
            l.delete()
            return redirect('packaged_lessons')
        if action is None and form.is_valid():
            it = form.save(commit=False)
            it.lesson, it.order = l, l.items.count() + 1
            it.save()
            messages.success(request, 'Part added.')
            return redirect('packaged_lesson', pk=l.pk)
    csrf = get_token(request)
    rows = [[i.order, i.get_kind_display(), i.title, (i.body[:80] + '…') if len(i.body) > 80 else i.body or i.url,
             post_button('', 'Remove', csrf, confirm='Remove this part?', fields={'action': 'delete_item', 'item': i.pk}) if can else ''] for i in l.items.all()]
    side = ''
    if can:
        toggle = 'unpublish' if l.status == 'PUBLISHED' else 'publish'
        side = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body d-flex gap-2 flex-wrap"><form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="action" value="{toggle}">'
                         f'<button class="btn btn-soft btn-sm">{"Unpublish" if toggle == "unpublish" else "Publish to learners"}</button></form>'
                         f'<form method="post" onsubmit="return confirm(\'Delete this lesson?\')"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="action" value="delete"><button class="btn btn-sm btn-outline-danger">Delete</button></form></div></div>')
    return page(request, kicker='Packaged lesson', title=l.title, intro=f'{l.subject.name} · {l.class_level}. {l.summary}', nav=LESSON_NAV, active='packaged_lessons', side_html=side,
                kpis=[('Status', l.get_status_display()), ('Parts', l.items.count()), ('Completed by', l.progress.count())],
                table={'title': 'Lesson content', 'headers': ['#', 'Type', 'Title', 'Content', ''], 'rows': rows, 'empty': 'No content yet.'}, form=form, form_title='Add a part', form_submit='Add part')


def _portal_students(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    return (guardian.students.filter(status='ACTIVE') if guardian else Student.objects.filter(user=request.user, status='ACTIVE')), bool(guardian)


@permission_required('portal.view')
def portal_lessons(request):
    students, _ = _portal_students(request)
    rows = []
    for s in students.select_related('class_level'):
        done = set(LessonProgress.objects.filter(student=s).values_list('lesson_id', flat=True))
        for l in PackagedLesson.objects.filter(status='PUBLISHED', class_level=s.class_level).select_related('subject'):
            rows.append([link(reverse('portal_lesson', args=[l.pk, s.pk]), l.title), l.subject.name, s.first_name, badge('Done', 'ok') if l.pk in done else badge('To do', 'warn')])
    return page(request, kicker='Learning', title='My lessons', intro='Lessons your teachers have prepared for your class.', nav=PORTAL_NAV, active='portal_lessons',
                table={'headers': ['Lesson', 'Subject', 'Learner', ''], 'rows': rows, 'empty': 'No lessons have been published for your class yet.'})


@permission_required('portal.view')
def portal_lesson(request, pk, student_id):
    students, is_guardian = _portal_students(request)
    student = get_object_or_404(students, pk=student_id)
    l = get_object_or_404(PackagedLesson.objects.select_related('subject'), pk=pk, status='PUBLISHED', class_level=student.class_level)
    if request.method == 'POST' and not is_guardian:
        LessonProgress.objects.get_or_create(lesson=l, student=student, defaults={'school': l.school})
        messages.success(request, 'Well done! Lesson marked as complete.')
        return redirect('portal_lessons')
    done = LessonProgress.objects.filter(lesson=l, student=student).exists()
    parts = ''.join(f'<div class="es-card mb-3"><div class="es-card-head"><h2>{escape(i.title)}</h2></div><div class="es-card-body">{_render_item(i)}</div></div>' for i in l.items.all())
    obj = ''.join(f'<li>{escape(o)}</li>' for o in l.objectives.splitlines() if o.strip())
    html = (f'<div class="es-card mb-3"><div class="es-card-body"><strong>By the end of this lesson you should be able to:</strong><ul class="mb-0">{obj or "<li>Follow the parts below.</li>"}</ul></div></div>{parts}')
    if not is_guardian:
        html += ('<div class="mb-3">' + ('<span class="badge text-bg-success">Completed</span>' if done else f'<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}"><button class="btn btn-primary">Mark lesson as done</button></form>') + '</div>')
    return page(request, kicker=l.subject.name, title=l.title, intro=l.summary, nav=PORTAL_NAV, active='portal_lessons', extra_html=mark_safe(html))
