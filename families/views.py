"""Families: parent–teacher meetings, surveys and consent forms (staff pages and parent/learner portal pages)."""
import csv
import hashlib
from collections import Counter
from datetime import datetime, timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponse, HttpResponseForbidden
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import Student, Guardian, StaffMember, AuditEvent
from school.portal_services import send_sms
from school.simple_page import page, style, badge, link, button, post_button, DateInput
from .models import (MeetingSession, MeetingSlot, Survey, SurveyQuestion, SurveyResponse, SurveyAnswer, ConsentForm, ConsentResponse)

NAV = [('meetings_home', 'Parent meetings'), ('surveys_home', 'Surveys'), ('consents_home', 'Consent forms')]
PORTAL_NAV = [('portal_meetings', 'Meetings'), ('portal_surveys', 'Surveys'), ('portal_consents', 'Consent forms')]


class TimeInput(forms.TimeInput):
    input_type = 'time'

    def __init__(self, *a, **kw):
        kw.setdefault('format', '%H:%M')
        super().__init__(*a, **kw)


def _my_students(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        return guardian, guardian.students.filter(status='ACTIVE').select_related('class_level')
    return None, Student.objects.filter(user=request.user, status='ACTIVE').select_related('class_level')


def _csrf(request):
    return f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'


def _responder_key(survey, user):
    return hashlib.sha256(f'{survey.pk}:{user.pk}:{settings.SECRET_KEY}'.encode()).hexdigest()


def _guardian_phones(students):
    phones = {}
    for s in students:
        for g in s.guardians.exclude(phone=''):
            phones.setdefault(g.phone.strip(), s)
    return phones


# ================================================================== meetings (staff)
class SessionForm(forms.ModelForm):
    class Meta:
        model = MeetingSession
        fields = ['title', 'date', 'start_time', 'end_time', 'slot_minutes', 'venue', 'notes']
        widgets = {'date': DateInput(), 'start_time': TimeInput(), 'end_time': TimeInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)

    def clean(self):
        d = super().clean()
        if d.get('start_time') and d.get('end_time') and d['end_time'] <= d['start_time']:
            self.add_error('end_time', 'The end time must be after the start time.')
        if d.get('slot_minutes') and not 5 <= d['slot_minutes'] <= 60:
            self.add_error('slot_minutes', 'Choose between 5 and 60 minutes.')
        return d


class SlotGenerateForm(forms.Form):
    teachers = forms.ModelMultipleChoiceField(queryset=StaffMember.objects.none(), widget=forms.CheckboxSelectMultiple, label='Teachers meeting parents')

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['teachers'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')


def make_slots(session, teachers):
    """Create the time slots for each teacher between the session start and end (existing slots are kept)."""
    tz = timezone.get_current_timezone()
    created = 0
    for t in teachers:
        cur = timezone.make_aware(datetime.combine(session.date, session.start_time), tz)
        end = timezone.make_aware(datetime.combine(session.date, session.end_time), tz)
        step = timedelta(minutes=session.slot_minutes)
        while cur + step <= end:
            _, new = MeetingSlot.objects.get_or_create(session=session, teacher=t, starts_at=cur, defaults={'ends_at': cur + step})
            created += int(new)
            cur += step
    return created


@permission_required('families.view')
def meetings_home(request):
    can = request_has_permission(request, 'families.manage')
    form = SessionForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        s = form.save(commit=False)
        s.created_by = request.user
        s.save()
        messages.success(request, 'Meeting day created. Now choose the teachers to generate their time slots.')
        return redirect('meeting_detail', pk=s.pk)
    rows = []
    for s in MeetingSession.objects.all():
        slots = s.slots.all()
        booked = slots.filter(status__in=['BOOKED', 'DONE', 'NOSHOW']).count()
        rows.append([link(reverse('meeting_detail', args=[s.pk]), s.title), s.date.strftime('%a %d %b %Y'), f'{s.start_time:%H:%M}–{s.end_time:%H:%M}', s.venue or '—',
                     f'{booked} / {slots.count()}', badge(s.get_status_display(), 'ok' if s.status == 'OPEN' else 'muted')])
    return page(request, kicker='Families', title='Parent–teacher meetings', intro='Create a meeting day, generate time slots for the teachers taking part, and parents book a slot from their portal.',
                nav=NAV, active='meetings_home', table={'headers': ['Meeting day', 'Date', 'Time', 'Venue', 'Booked', 'Status'], 'rows': rows, 'numeric': {4}, 'empty': 'No meeting days yet.'},
                form=form, form_title='New meeting day', form_submit='Create meeting day')


@permission_required('families.view')
def meeting_detail(request, pk):
    s = get_object_or_404(MeetingSession, pk=pk)
    can = request_has_permission(request, 'families.manage')
    gen = SlotGenerateForm(request.POST or None) if can else None
    if request.method == 'POST' and can:
        action = request.POST.get('action')
        if action == 'generate' and gen.is_valid():
            n = make_slots(s, gen.cleaned_data['teachers'])
            messages.success(request, f'{n} new time slot(s) created.')
            return redirect('meeting_detail', pk=s.pk)
        if action in ('open', 'close'):
            s.status = 'OPEN' if action == 'open' else 'CLOSED'
            s.save(update_fields=['status', 'updated_at'])
            return redirect('meeting_detail', pk=s.pk)
        if action in ('done', 'noshow', 'release'):
            slot = get_object_or_404(MeetingSlot, pk=request.POST.get('slot'), session=s)
            if action == 'release':
                slot.status, slot.guardian, slot.student, slot.parent_note = 'FREE', None, None, ''
            else:
                slot.status = 'DONE' if action == 'done' else 'NOSHOW'
            slot.teacher_notes = (request.POST.get('notes') or slot.teacher_notes)[:1000]
            slot.save()
            return redirect('meeting_detail', pk=s.pk)
        if action == 'remind':
            n = 0
            for slot in s.slots.filter(status='BOOKED').select_related('guardian', 'teacher', 'student'):
                if slot.guardian and slot.guardian.phone:
                    send_sms(recipient=slot.guardian.phone.strip(), user=request.user, message=(
                        f'{request.current_school.name}: reminder of your meeting with {slot.teacher.full_name} about {slot.student.first_name if slot.student else "your child"} '
                        f'on {timezone.localtime(slot.starts_at):%a %d %b at %H:%M}. Venue: {s.venue or "school"}.')[:480])
                    n += 1
            messages.success(request, f'{n} reminder SMS sent.')
            return redirect('meeting_detail', pk=s.pk)
    csrf = get_token(request)
    rows = []
    for sl in s.slots.select_related('teacher', 'guardian', 'student', 'student__class_level'):
        tone = {'FREE': 'muted', 'BOOKED': 'info', 'DONE': 'ok', 'NOSHOW': 'bad'}[sl.status]
        who = f'{sl.guardian.full_name} for {sl.student.full_name} ({sl.student.class_level})' if sl.guardian and sl.student else '—'
        act = ''
        if can and sl.status == 'BOOKED':
            act = post_button('', 'Held', csrf, fields={'action': 'done', 'slot': sl.pk}) + ' ' + post_button('', 'No-show', csrf, fields={'action': 'noshow', 'slot': sl.pk}) + ' ' + \
                  post_button('', 'Release', csrf, confirm='Free this slot so another parent can book it?', fields={'action': 'release', 'slot': sl.pk})
        rows.append([f'{timezone.localtime(sl.starts_at):%H:%M}', sl.teacher.full_name, who, sl.parent_note or '—', badge(sl.get_status_display(), tone), mark_safe(act) if act else ''])
    total, booked = s.slots.count(), s.slots.exclude(status='FREE').count()
    actions = []
    if can:
        actions = [('#', 'Close booking' if s.status == 'OPEN' else 'Reopen booking', 'btn btn-soft btn-sm d-none')]
    side = ''
    if can:
        side = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body d-flex gap-2 flex-wrap"><form method="post" class="d-inline">{_csrf(request)}<input type="hidden" name="action" value="{"close" if s.status == "OPEN" else "open"}">'
                         f'<button class="btn btn-soft btn-sm">{"Close booking" if s.status == "OPEN" else "Reopen booking"}</button></form>'
                         f'<form method="post" class="d-inline">{_csrf(request)}<input type="hidden" name="action" value="remind"><button class="btn btn-soft btn-sm">SMS reminders to booked parents</button></form></div></div>')
    return page(request, kicker='Parent meetings', title=s.title, intro=f'{s.date:%A %d %B %Y}, {s.start_time:%H:%M}–{s.end_time:%H:%M}, {s.slot_minutes}-minute slots. Venue: {s.venue or "to be announced"}.',
                nav=NAV, active='meetings_home', kpis=[('Slots', total), ('Booked', booked), ('Free', total - booked), ('Status', s.get_status_display())], side_html=side,
                table={'headers': ['Time', 'Teacher', 'Parent / learner', 'Topic', 'Status', ''], 'rows': rows, 'empty': 'No slots yet: choose the teachers and generate slots.'},
                form=gen, form_title='Generate time slots', form_submit='Generate slots', form_hidden={'action': 'generate'},
                form_note='Slots are created for every teacher you tick, from the start time to the end time. Existing slots are kept.')


# ================================================================== meetings (portal)
@permission_required('portal.view')
def portal_meetings(request):
    guardian, students = _my_students(request)
    if not guardian:
        return page(request, kicker='Meetings', title='Parent–teacher meetings', nav=PORTAL_NAV, active='portal_meetings', intro='Meetings are booked by parents and guardians.',
                    table={'headers': ['Notice'], 'rows': [['Ask your parent or guardian to book a meeting from their account.']]})
    students = list(students)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'book':
            slot = MeetingSlot.objects.select_related('session', 'teacher').filter(pk=request.POST.get('slot')).first()
            student = next((s for s in students if str(s.pk) == request.POST.get('student')), None)
            if not slot or not student:
                messages.error(request, 'Choose a time slot and the learner it is about.')
            elif slot.session.status != 'OPEN':
                messages.error(request, 'Booking for this meeting day is closed.')
            else:
                clash = MeetingSlot.objects.filter(session=slot.session, guardian=guardian, starts_at__lt=slot.ends_at, ends_at__gt=slot.starts_at).exists()
                if clash:
                    messages.error(request, 'You already have a meeting at that time.')
                else:
                    with transaction.atomic():
                        updated = MeetingSlot.all_objects.filter(pk=slot.pk, status='FREE').update(status='BOOKED', guardian=guardian, student=student,
                                                                                                    parent_note=(request.POST.get('note') or '')[:240])
                    messages.success(request, f'Booked with {slot.teacher.full_name} at {timezone.localtime(slot.starts_at):%H:%M}.') if updated else \
                        messages.error(request, 'Sorry, that slot was just taken. Please pick another.')
        elif action == 'cancel':
            MeetingSlot.all_objects.filter(pk=request.POST.get('slot'), guardian=guardian, status='BOOKED').update(status='FREE', guardian=None, student=None, parent_note='')
            messages.success(request, 'Booking cancelled.')
        return redirect('portal_meetings')
    mine = MeetingSlot.objects.filter(guardian=guardian).exclude(status='FREE').select_related('teacher', 'student', 'session').order_by('starts_at')
    csrf = get_token(request)
    rows = [[f'{timezone.localtime(m.starts_at):%a %d %b, %H:%M}', m.teacher.full_name, m.student.full_name if m.student else '—', m.session.venue or '—', badge(m.get_status_display(), 'info' if m.status == 'BOOKED' else 'muted'),
             post_button('', 'Cancel', csrf, confirm='Cancel this booking?', fields={'action': 'cancel', 'slot': m.pk}) if m.status == 'BOOKED' and m.starts_at > timezone.now() else ''] for m in mine]
    options = ''.join(f'<option value="{s.pk}">{escape(s.full_name)} ({escape(str(s.class_level))})</option>' for s in students)
    html = ''
    for sess in MeetingSession.objects.filter(status='OPEN', date__gte=timezone.localdate()).order_by('date'):
        free = sess.slots.filter(status='FREE', starts_at__gt=timezone.now()).select_related('teacher').order_by('teacher__full_name', 'starts_at')
        by_t = {}
        for sl in free:
            by_t.setdefault(sl.teacher.full_name, []).append(sl)
        body = ''
        for name, slots in by_t.items():
            body += f'<div class="mb-2"><div class="fw-semibold small">{escape(name)}</div><div class="d-flex flex-wrap gap-1">'
            for sl in slots:
                body += (f'<form method="post" class="d-inline">{_csrf(request)}<input type="hidden" name="action" value="book"><input type="hidden" name="slot" value="{sl.pk}">'
                         f'<button class="btn btn-sm btn-soft" title="Book">{timezone.localtime(sl.starts_at):%H:%M}</button></form>')
            body += '</div></div>'
        html += (f'<div class="es-card mb-3"><div class="es-card-head"><h2>{escape(sess.title)} · {sess.date:%a %d %b}</h2></div><div class="es-card-body">'
                 f'<form method="post" class="row g-2 mb-3">{_csrf(request)}<div class="col-md-4"><label class="small fw-semibold">Learner</label><select class="form-select form-select-sm" id="stu{sess.pk}" onchange="document.querySelectorAll(\'.stu-{sess.pk}\').forEach(e=>e.value=this.value)">{options}</select></div></form>'
                 + (body.replace('<form method="post" class="d-inline">', f'<form method="post" class="d-inline" onsubmit="this.querySelector(\'.stu\').value=document.getElementById(\'stu{sess.pk}\').value">').replace('<button class="btn btn-sm btn-soft" title="Book">', '<input type="hidden" class="stu" name="student" value=""><button class="btn btn-sm btn-soft" title="Book">') or '<div class="muted small">No free slots left.</div>')
                 + '</div></div>')
    return page(request, kicker='Meetings', title='Parent–teacher meetings', intro='Pick the learner, then tap a free time with the teacher you want to meet.', nav=PORTAL_NAV, active='portal_meetings',
                extra_html=html or '<div class="es-card es-card-body muted mb-3">No meeting days are open for booking right now.</div>',
                table={'title': 'My bookings', 'headers': ['When', 'Teacher', 'Learner', 'Venue', 'Status', ''], 'rows': rows, 'empty': 'You have no bookings.'})


# ================================================================== surveys (staff)
class SurveyForm(forms.ModelForm):
    class Meta:
        model = Survey
        fields = ['title', 'description', 'audience', 'anonymous', 'closes_on']
        widgets = {'closes_on': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


class QuestionForm(forms.ModelForm):
    class Meta:
        model = SurveyQuestion
        fields = ['text', 'kind', 'choices', 'required']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['choices'].widget.attrs['rows'] = 3
        style(self)

    def clean(self):
        d = super().clean()
        if d.get('kind') in ('CHOICE', 'MULTI') and len(SurveyQuestion(choices=d.get('choices') or '').choice_list()) < 2:
            self.add_error('choices', 'Give at least two choices, one per line.')
        return d


@permission_required('families.view')
def surveys_home(request):
    can = request_has_permission(request, 'families.manage')
    form = SurveyForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        sv = form.save(commit=False)
        sv.created_by = request.user
        sv.save()
        messages.success(request, 'Survey created. Add your questions, then open it.')
        return redirect('survey_detail', pk=sv.pk)
    rows = [[link(reverse('survey_detail', args=[s.pk]), s.title), s.get_audience_display(), s.questions.count(), s.responses.count(),
             f'{s.closes_on:%d %b %Y}' if s.closes_on else '—', badge(s.get_status_display(), {'OPEN': 'ok', 'DRAFT': 'muted', 'CLOSED': 'warn'}[s.status])] for s in Survey.objects.all()]
    return page(request, kicker='Families', title='Surveys', intro='Ask parents, learners or staff for feedback. Answers are summarised for you; anonymous surveys never store names.',
                nav=NAV, active='surveys_home', table={'headers': ['Survey', 'For', 'Questions', 'Responses', 'Closes', 'Status'], 'rows': rows, 'numeric': {2, 3}, 'empty': 'No surveys yet.'},
                form=form, form_title='New survey', form_submit='Create survey')


def _summary(q):
    answers = list(q.answers.values_list('value', flat=True))
    if q.kind == 'RATING':
        nums = [int(a) for a in answers if a.isdigit()]
        return f'Average {sum(nums) / len(nums):.2f} / 5 from {len(nums)} answer(s)' if nums else 'No answers yet'
    if q.kind in ('CHOICE', 'YESNO'):
        c = Counter(answers)
        return '; '.join(f'{k}: {v}' for k, v in c.most_common()) or 'No answers yet'
    if q.kind == 'MULTI':
        c = Counter(x for a in answers for x in a.split('\n') if x)
        return '; '.join(f'{k}: {v}' for k, v in c.most_common()) or 'No answers yet'
    return f'{len([a for a in answers if a.strip()])} written answer(s)'


@permission_required('families.view')
def survey_detail(request, pk):
    sv = get_object_or_404(Survey, pk=pk)
    can = request_has_permission(request, 'families.manage')
    form = QuestionForm(request.POST or None) if can else None
    if request.method == 'POST' and can:
        action = request.POST.get('action')
        if action in ('open', 'close', 'draft'):
            if action == 'open' and not sv.questions.exists():
                messages.error(request, 'Add at least one question before opening the survey.')
            else:
                sv.status = {'open': 'OPEN', 'close': 'CLOSED', 'draft': 'DRAFT'}[action]
                sv.save(update_fields=['status', 'updated_at'])
            return redirect('survey_detail', pk=sv.pk)
        if action == 'delete_question':
            if sv.responses.exists():
                messages.error(request, 'Questions cannot be removed once there are responses.')
            else:
                sv.questions.filter(pk=request.POST.get('q')).delete()
            return redirect('survey_detail', pk=sv.pk)
        if action == 'delete':
            sv.delete()
            return redirect('surveys_home')
        if action is None and form.is_valid():
            if sv.responses.exists():
                messages.error(request, 'Questions cannot be added once there are responses.')
            else:
                qn = form.save(commit=False)
                qn.survey = sv
                qn.order = (sv.questions.count() + 1)
                qn.save()
                messages.success(request, 'Question added.')
            return redirect('survey_detail', pk=sv.pk)
    if request.GET.get('export') == 'csv' and can:
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="survey_responses.csv"'
        w = csv.writer(resp)
        qs = list(sv.questions.all())
        w.writerow(['Submitted'] + [q.text for q in qs] + ([] if sv.anonymous else ['Respondent']))
        for r in sv.responses.all().order_by('created_at'):
            by_q = {a.question_id: a.value.replace('\n', ', ') for a in r.answers.all()}
            w.writerow([r.created_at.strftime('%Y-%m-%d %H:%M')] + [by_q.get(q.pk, '') for q in qs] + ([] if sv.anonymous else [r.user.get_username() if r.user else '']))
        return resp
    csrf = get_token(request)
    rows = []
    for q in sv.questions.all():
        rows.append([q.order, q.text + (' *' if q.required else ''), q.get_kind_display(), _summary(q),
                     post_button('', 'Remove', csrf, confirm='Remove this question?', fields={'action': 'delete_question', 'q': q.pk}) if can and not sv.responses.exists() else ''])
    side = ''
    if can:
        buttons = []
        if sv.status != 'OPEN':
            buttons.append(('open', 'Open survey'))
        if sv.status == 'OPEN':
            buttons.append(('close', 'Close survey'))
        if sv.status != 'DRAFT':
            buttons.append(('draft', 'Back to draft'))
        html = ''.join(f'<form method="post" class="d-inline">{_csrf(request)}<input type="hidden" name="action" value="{a}"><button class="btn btn-soft btn-sm">{label}</button></form>' for a, label in buttons)
        html += (f'<form method="post" class="d-inline" onsubmit="return confirm(\'Delete this survey and all its answers?\')">{_csrf(request)}'
                 '<input type="hidden" name="action" value="delete"><button class="btn btn-sm btn-outline-danger">Delete</button></form>')
        side = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body d-flex gap-2 flex-wrap">{html}</div></div>')
    actions = [(f'?export=csv', 'Export answers (CSV)', 'btn btn-soft btn-sm')] if can else []
    return page(request, kicker='Surveys', title=sv.title, intro=sv.description, nav=NAV, active='surveys_home', actions=actions, side_html=side,
                kpis=[('Status', sv.get_status_display()), ('For', sv.get_audience_display()), ('Responses', sv.responses.count()), ('Anonymous', 'Yes' if sv.anonymous else 'No')],
                table={'title': 'Questions and results', 'headers': ['#', 'Question', 'Type', 'Results', ''], 'rows': rows, 'empty': 'No questions yet.'},
                form=form, form_title='Add a question', form_submit='Add question')


# ================================================================== surveys (portal + staff answering)
def _audience_for(request):
    guardian = Guardian.objects.filter(user=request.user).first()
    if guardian:
        return 'PARENTS'
    if Student.objects.filter(user=request.user).exists():
        return 'STUDENTS'
    return 'STAFF'


@login_required
def my_surveys(request):
    aud = _audience_for(request)
    if request.user.is_staff and not Guardian.objects.filter(user=request.user).exists():
        aud = 'STAFF'
    done = set(SurveyResponse.objects.filter(responder_key__in=[_responder_key(s, request.user) for s in Survey.objects.all()]).values_list('survey_id', flat=True))
    rows = []
    for s in Survey.objects.filter(status='OPEN', audience=aud):
        if not s.is_open:
            continue
        rows.append([link(reverse('survey_answer', args=[s.pk]), s.title), s.description[:120] or '—', f'{s.closes_on:%d %b %Y}' if s.closes_on else '—',
                     badge('Answered', 'ok') if s.pk in done else badge('Waiting for you', 'warn')])
    nav = PORTAL_NAV if not request.user.is_staff else []
    return page(request, kicker='Surveys', title='Surveys for you', nav=nav, active='portal_surveys', intro='Your answers help the school improve.',
                table={'headers': ['Survey', 'About', 'Closes', ''], 'rows': rows, 'empty': 'No surveys are open for you right now.'})


@login_required
def survey_answer(request, pk):
    sv = get_object_or_404(Survey, pk=pk)
    aud = 'STAFF' if request.user.is_staff and not Guardian.objects.filter(user=request.user).exists() else _audience_for(request)
    if sv.audience != aud or not sv.is_open:
        return HttpResponseForbidden('This survey is not open to you.')
    key = _responder_key(sv, request.user)
    if SurveyResponse.objects.filter(survey=sv, responder_key=key).exists():
        messages.info(request, 'You have already answered this survey. Thank you!')
        return redirect('my_surveys')
    qs = list(sv.questions.all())
    errors = {}
    if request.method == 'POST':
        values = {}
        for q in qs:
            if q.kind == 'MULTI':
                v = '\n'.join(x for x in request.POST.getlist(f'q{q.pk}') if x in q.choice_list())
            else:
                v = (request.POST.get(f'q{q.pk}') or '').strip()
                if q.kind == 'CHOICE' and v not in q.choice_list():
                    v = ''
                if q.kind == 'YESNO' and v not in ('Yes', 'No'):
                    v = ''
                if q.kind == 'RATING' and v not in ('1', '2', '3', '4', '5'):
                    v = ''
            if q.required and not v:
                errors[q.pk] = 'Please answer this question.'
            values[q.pk] = v[:2000]
        if not errors:
            try:
                with transaction.atomic():
                    r = SurveyResponse.objects.create(survey=sv, responder_key=key, user=None if sv.anonymous else request.user)
                    SurveyAnswer.objects.bulk_create([SurveyAnswer(school=sv.school, response=r, question=q, value=values[q.pk]) for q in qs if values[q.pk]])
            except IntegrityError:
                pass
            messages.success(request, 'Thank you, your answers were submitted.')
            return redirect('my_surveys')
    html = f'<form method="post" class="es-card"><div class="es-card-body d-grid gap-3">{_csrf(request)}'
    for q in qs:
        html += f'<div><div class="fw-semibold mb-1">{escape(q.text)}{" *" if q.required else ""}</div>'
        posted = request.POST.getlist(f'q{q.pk}') if request.method == 'POST' else []
        if q.kind == 'TEXT':
            html += f'<textarea name="q{q.pk}" rows="3" class="form-control">{escape(posted[0] if posted else "")}</textarea>'
        elif q.kind == 'RATING':
            html += '<div class="d-flex gap-3">' + ''.join(f'<label><input type="radio" name="q{q.pk}" value="{n}" {"checked" if str(n) in posted else ""}> {n}</label>' for n in range(1, 6)) + '</div><div class="small muted">1 = poor, 5 = excellent</div>'
        elif q.kind == 'YESNO':
            html += '<div class="d-flex gap-3">' + ''.join(f'<label><input type="radio" name="q{q.pk}" value="{v}" {"checked" if v in posted else ""}> {v}</label>' for v in ('Yes', 'No')) + '</div>'
        elif q.kind == 'CHOICE':
            html += ''.join(f'<div><label><input type="radio" name="q{q.pk}" value="{escape(c)}" {"checked" if c in posted else ""}> {escape(c)}</label></div>' for c in q.choice_list())
        else:
            html += ''.join(f'<div><label><input type="checkbox" name="q{q.pk}" value="{escape(c)}" {"checked" if c in posted else ""}> {escape(c)}</label></div>' for c in q.choice_list())
        if q.pk in errors:
            html += f'<div class="text-danger small">{errors[q.pk]}</div>'
        html += '</div>'
    html += '<div><button class="btn btn-primary">Submit answers</button></div></div></form>'
    note = 'This survey is anonymous: your name is not stored with your answers.' if sv.anonymous else 'Your name is recorded with your answers.'
    return page(request, kicker='Survey', title=sv.title, intro=f'{sv.description} {note}'.strip(), nav=[], extra_html=mark_safe(html))


# ================================================================== consent forms (staff)
class ConsentFormForm(forms.ModelForm):
    class Meta:
        model = ConsentForm
        fields = ['title', 'body', 'class_level', 'event_date', 'deadline']
        widgets = {'event_date': DateInput(), 'deadline': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


@permission_required('families.view')
def consents_home(request):
    can = request_has_permission(request, 'families.manage')
    form = ConsentFormForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        c = form.save(commit=False)
        c.created_by = request.user
        c.save()
        messages.success(request, 'Consent form created. Review it and open it to parents.')
        return redirect('consent_detail', pk=c.pk)
    rows = []
    for c in ConsentForm.objects.select_related('class_level'):
        total = c.learners().count()
        yes = c.responses.filter(decision='YES').count()
        rows.append([link(reverse('consent_detail', args=[c.pk]), c.title), str(c.class_level) if c.class_level_id else 'All classes', f'{c.event_date:%d %b %Y}' if c.event_date else '—',
                     f'{yes} yes · {c.responses.filter(decision="NO").count()} no · {total - c.responses.count()} waiting', badge(c.get_status_display(), {'OPEN': 'ok', 'DRAFT': 'muted', 'CLOSED': 'warn'}[c.status])])
    return page(request, kicker='Families', title='Consent forms', intro='Ask parents for permission (trips, photos, medical treatment, sports). A typed name is recorded as the signature, with the date and time.',
                nav=NAV, active='consents_home', table={'headers': ['Form', 'For', 'Event date', 'Responses', 'Status'], 'rows': rows, 'empty': 'No consent forms yet.'},
                form=form, form_title='New consent form', form_submit='Create form')


@permission_required('families.view')
def consent_detail(request, pk):
    c = get_object_or_404(ConsentForm, pk=pk)
    can = request_has_permission(request, 'families.manage')
    if request.method == 'POST' and can:
        action = request.POST.get('action')
        if action in ('open', 'close'):
            c.status = 'OPEN' if action == 'open' else 'CLOSED'
            c.save(update_fields=['status', 'updated_at'])
        elif action == 'remind':
            answered = set(c.responses.values_list('student_id', flat=True))
            waiting = [s for s in c.learners().prefetch_related('guardians') if s.pk not in answered]
            n = 0
            for phone, stu in _guardian_phones(waiting).items():
                send_sms(recipient=phone, user=request.user, message=(f'{request.current_school.name}: please give or decline consent for "{c.title}" for {stu.first_name} on the parent portal'
                                                                       f'{" by " + c.deadline.strftime("%d %b") if c.deadline else ""}.')[:480])
                n += 1
            messages.success(request, f'Reminder SMS sent to {n} parent(s).')
        return redirect('consent_detail', pk=c.pk)
    responses = {r.student_id: r for r in c.responses.select_related('guardian')}
    learners = list(c.learners().select_related('class_level', 'stream').order_by('class_level__name', 'last_name'))
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="consent_responses.csv"'
        w = csv.writer(resp)
        w.writerow(['Learner', 'Admission no.', 'Class', 'Decision', 'Signed by', 'When', 'Note'])
        for s_ in learners:
            r = responses.get(s_.pk)
            w.writerow([s_.full_name, s_.admission_number, str(s_.class_level), r.get_decision_display() if r else 'Waiting', r.signed_name if r else '',
                        timezone.localtime(r.responded_at).strftime('%Y-%m-%d %H:%M') if r else '', r.note if r else ''])
        return resp
    rows = []
    for s_ in learners:
        r = responses.get(s_.pk)
        rows.append([s_.full_name, str(s_.class_level), badge(r.get_decision_display(), 'ok' if r.decision == 'YES' else 'bad') if r else badge('Waiting', 'warn'),
                     r.signed_name if r else '—', timezone.localtime(r.responded_at).strftime('%d %b %H:%M') if r else '—', r.note if r and r.note else ''])
    yes = sum(1 for r in responses.values() if r.decision == 'YES')
    side = ''
    if can:
        side = mark_safe('<div class="es-card mb-3"><div class="es-card-body d-flex gap-2 flex-wrap">'
                         f'<form method="post">{_csrf(request)}<input type="hidden" name="action" value="{"close" if c.status == "OPEN" else "open"}"><button class="btn btn-soft btn-sm">{"Close form" if c.status == "OPEN" else "Open to parents"}</button></form>'
                         f'<form method="post">{_csrf(request)}<input type="hidden" name="action" value="remind"><button class="btn btn-soft btn-sm">SMS parents still waiting</button></form></div></div>')
    return page(request, kicker='Consent form', title=c.title, intro=c.body, nav=NAV, active='consents_home', side_html=side, actions=[('?export=csv', 'Export CSV', 'btn btn-soft btn-sm')],
                kpis=[('Consent given', yes, '#15803d'), ('Declined', len(responses) - yes, '#dc2626'), ('Waiting', c.learners().count() - len(responses)), ('Status', c.get_status_display())],
                table={'headers': ['Learner', 'Class', 'Decision', 'Signed by', 'When', 'Note'], 'rows': rows, 'empty': 'No learners.'})


# ================================================================== consent forms (portal)
class ConsentAnswerForm(forms.Form):
    decision = forms.ChoiceField(choices=ConsentResponse.DECISION, widget=forms.RadioSelect)
    signed_name = forms.CharField(max_length=160, label='Type your full name to sign')
    note = forms.CharField(max_length=240, required=False, label='Note to the school (optional)')


@permission_required('portal.view')
def portal_consents(request):
    guardian, students = _my_students(request)
    students = list(students)
    rows = []
    for c in ConsentForm.objects.filter(status='OPEN').select_related('class_level'):
        for s in students:
            if c.class_level_id and s.class_level_id != c.class_level_id:
                continue
            r = ConsentResponse.objects.filter(form=c, student=s).first()
            rows.append([link(reverse('portal_consent_sign', args=[c.pk, s.pk]), c.title), s.full_name, f'{c.deadline:%d %b %Y}' if c.deadline else '—',
                         badge(r.get_decision_display(), 'ok' if r.decision == 'YES' else 'bad') if r else badge('Waiting for you', 'warn')])
    return page(request, kicker='Consent', title='Consent forms', nav=PORTAL_NAV, active='portal_consents', intro='Open a form to read it and give or decline consent.',
                table={'headers': ['Form', 'Learner', 'Deadline', 'Status'], 'rows': rows, 'empty': 'No consent forms need your attention.'})


@permission_required('portal.view')
def portal_consent_sign(request, pk, student_id):
    guardian, students = _my_students(request)
    if not guardian:
        return HttpResponseForbidden('Only a parent or guardian can give consent.')
    c = get_object_or_404(ConsentForm, pk=pk, status='OPEN')
    student = get_object_or_404(students, pk=student_id)
    if c.class_level_id and student.class_level_id != c.class_level_id:
        return HttpResponseForbidden('This form is not for this learner.')
    existing = ConsentResponse.objects.filter(form=c, student=student).first()
    form = ConsentAnswerForm(request.POST or None, initial={'decision': existing.decision, 'signed_name': existing.signed_name, 'note': existing.note} if existing else {'signed_name': guardian.full_name})
    style(form)
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        ConsentResponse.objects.update_or_create(form=c, student=student, defaults={'school': c.school, 'guardian': guardian, 'decision': cd['decision'], 'signed_name': cd['signed_name'].strip(),
                                                                                    'note': cd['note'], 'responded_at': timezone.now()})
        messages.success(request, 'Your response was recorded. You can change it until the form closes.')
        return redirect('portal_consents')
    return page(request, kicker='Consent', title=c.title, intro=f'For {student.full_name} ({student.class_level}). ' + c.body, nav=PORTAL_NAV, active='portal_consents',
                form=form, form_title='Your response', form_submit='Sign and submit')
