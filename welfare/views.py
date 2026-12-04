"""Discipline, health (confidential) and clubs & societies."""
from django import forms
from django.contrib import messages
from django.db.models import Count, Q
from django.http import Http404
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from school.access_control import permission_required, request_has_permission
from school.models import Student, StaffMember, AuditEvent
from school.portal_services import send_sms
from school.simple_page import page, style, badge, link, button, post_button, DateInput, DateTimeInput
from .models import DisciplineCase, HealthProfile, SickBayVisit, Club, ClubMember, ClubActivity
from django.utils.html import format_html

D_NAV = [('discipline_list', 'Discipline cases')]
H_NAV = [('health_visits', 'Sick bay'), ('health_profiles', 'Health profiles')]
C_NAV = [('club_list', 'Clubs & societies')]
SEV_TONE = {'MINOR': 'muted', 'MODERATE': 'warn', 'MAJOR': 'bad'}


def _students():
    return Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'last_name', 'first_name')


def _guardian_phone(student):
    g = student.guardians.exclude(phone='').first()
    return g.phone.strip() if g else ''


def _school_name(request):
    s = getattr(request, 'current_school', None)
    return s.name if s else 'School'


def _search_bar(q, extra=''):
    return (f'<form class="es-card es-card-body d-flex gap-2 flex-wrap mb-3 no-print" method="get">{extra}<input name="q" value="{escape(q)}" '
            'class="form-control form-control-sm" style="max-width:240px" placeholder="Search learner or adm no."><button class="btn btn-sm btn-soft">Filter</button></form>')


def _student_q(qs, q, prefix='student__'):
    if not q:
        return qs
    return qs.filter(Q(**{prefix + 'first_name__icontains': q}) | Q(**{prefix + 'last_name__icontains': q}) | Q(**{prefix + 'admission_number__icontains': q}))


# ------------------------------------------------------------------ discipline
class CaseForm(forms.ModelForm):
    notify_parent = forms.BooleanField(label='SMS the parent / guardian now', required=False)

    class Meta:
        model = DisciplineCase
        fields = ['student', 'date', 'category', 'severity', 'description', 'action', 'action_notes', 'follow_up', 'status']
        widgets = {'date': DateInput(), 'follow_up': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = _students()
        if not self.instance.pk:
            self.fields.pop('status')
        style(self)


def _notify_case(request, case):
    phone = _guardian_phone(case.student)
    if not phone:
        return False
    action = f' Action: {case.get_action_display()}.' if case.action else ''
    send_sms(recipient=phone, message=(f'{_school_name(request)}: {case.student.first_name} ({case.student.admission_number}) — {case.get_category_display().lower()} '
                                       f'on {case.date:%d %b}.{action} Please contact the school.')[:480], user=request.user)
    case.parent_notified_at = timezone.now()
    case.save(update_fields=['parent_notified_at', 'updated_at'])
    return True


@permission_required('discipline.view')
def discipline_list(request):
    can = request_has_permission(request, 'discipline.manage')
    form = CaseForm(request.POST or None) if can else None
    if request.method == 'POST' and can and form.is_valid():
        case = form.save(commit=False)
        case.reported_by = request.user
        case.save()
        sent = form.cleaned_data.get('notify_parent') and _notify_case(request, case)
        messages.success(request, 'Case recorded' + ('; parent notified by SMS.' if sent else '.'))
        return redirect('discipline_list')
    status = request.GET.get('status', 'OPEN')
    q = (request.GET.get('q') or '').strip()
    qs = DisciplineCase.objects.select_related('student', 'student__class_level', 'student__stream', 'reported_by')
    if status in ('OPEN', 'CLOSED'):
        qs = qs.filter(status=status)
    if request.GET.get('category'):
        qs = qs.filter(category=request.GET['category'])
    qs = _student_q(qs, q)
    rows = [[c.date.strftime('%d %b %Y'), link(reverse('learner_welfare', args=[c.student_id]), c.student.full_name), f'{c.student.class_level} {c.student.stream or ""}',
             c.get_category_display(), badge(c.get_severity_display(), SEV_TONE[c.severity]), c.get_action_display() if c.action else '—',
             badge('Notified', 'ok') if c.parent_notified_at else '—', badge(c.get_status_display(), 'info' if c.status == 'OPEN' else 'muted'),
             button(reverse('discipline_case', args=[c.pk]), 'Open')] for c in qs[:400]]
    month = timezone.localdate().replace(day=1)
    all_cases = DisciplineCase.objects.all()
    kpis = [('Open cases', all_cases.filter(status='OPEN').count()), ('This month', all_cases.filter(date__gte=month).count()),
            ('Major (this month)', all_cases.filter(date__gte=month, severity='MAJOR').count(), '#dc2626'),
            ('Follow-ups due', all_cases.filter(status='OPEN', follow_up__lte=timezone.localdate()).count())]
    tabs = ''.join(f'<a class="{"on" if status == k else ""}" href="?status={k}">{v}</a>' for k, v in [('OPEN', 'Open'), ('CLOSED', 'Closed'), ('all', 'All')])
    cats = '<select name="category" class="form-select form-select-sm" style="max-width:220px"><option value="">All categories</option>' + ''.join(
        f'<option value="{k}" {"selected" if request.GET.get("category") == k else ""}>{v}</option>' for k, v in DisciplineCase.CATEGORY) + f'</select><input type="hidden" name="status" value="{escape(status)}">'
    return page(request, kicker='Discipline', title='Discipline cases', intro='Record incidents, the action taken and follow-ups. Parents can be notified by SMS.',
                nav=D_NAV, active='discipline_list', kpis=kpis, extra_html=f'<nav class="an-tabs" style="border:0;margin-bottom:8px">{tabs}</nav>' + _search_bar(q, cats),
                table={'headers': ['Date', 'Learner', 'Class', 'Category', 'Severity', 'Action', 'Parent', 'Status', ''], 'rows': rows, 'empty': 'No cases.'},
                form=form, form_title='Record a case', form_submit='Record case')


@permission_required('discipline.view')
def discipline_case(request, pk):
    case = get_object_or_404(DisciplineCase.objects.select_related('student'), pk=pk)
    can = request_has_permission(request, 'discipline.manage')
    form = CaseForm(request.POST or None, instance=case) if can else None
    if request.method == 'POST' and can and form.is_valid():
        form.save()
        sent = form.cleaned_data.get('notify_parent') and _notify_case(request, case)
        messages.success(request, 'Case updated' + ('; parent notified by SMS.' if sent else '.'))
        return redirect('discipline_case', pk=case.pk)
    history = DisciplineCase.objects.filter(student=case.student).exclude(pk=case.pk)
    return page(request, kicker='Discipline', title=f'{case.student.full_name} — {case.get_category_display()}',
                intro=format_html('{} · {} · reported by {}<br>{}', f'{case.date:%d %b %Y}', case.get_severity_display(),
                                  (case.reported_by.get_full_name() or case.reported_by.username) if case.reported_by else '—', case.description),
                nav=D_NAV, active='discipline_list', actions=[(reverse('learner_welfare', args=[case.student_id]), 'Learner record')],
                table={'title': 'Earlier cases for this learner', 'headers': ['Date', 'Category', 'Severity', 'Action', 'Status'],
                       'rows': [[c.date.strftime('%d %b %Y'), c.get_category_display(), c.get_severity_display(), c.get_action_display() or '—', c.get_status_display()] for c in history],
                       'empty': 'No earlier cases.'},
                form=form, form_title='Update case', form_submit='Save')


# ------------------------------------------------------------------ health
class ProfileForm(forms.ModelForm):
    class Meta:
        model = HealthProfile
        fields = ['student', 'blood_group', 'allergies', 'conditions', 'medication', 'insurance', 'doctor', 'doctor_phone', 'emergency_contact', 'emergency_phone', 'notes']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        taken = HealthProfile.objects.exclude(pk=self.instance.pk or 0).values_list('student_id', flat=True)
        self.fields['student'].queryset = _students().exclude(pk__in=taken)
        style(self)


class VisitForm(forms.ModelForm):
    notify_parent = forms.BooleanField(label='SMS the parent / guardian', required=False)

    class Meta:
        model = SickBayVisit
        fields = ['student', 'visited_at', 'complaint', 'temperature', 'treatment', 'outcome']
        widgets = {'visited_at': DateTimeInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = _students()
        style(self)


@permission_required('health.view')
def health_visits(request):
    can = request_has_permission(request, 'health.manage')
    form = VisitForm(request.POST or None, initial={'visited_at': timezone.localtime().strftime('%Y-%m-%dT%H:%M')}) if can else None
    if request.method == 'POST' and can and form.is_valid():
        v = form.save(commit=False)
        v.attended_by = request.user
        if form.cleaned_data.get('notify_parent'):
            phone = _guardian_phone(v.student)
            if phone:
                send_sms(recipient=phone, message=(f'{_school_name(request)}: {v.student.first_name} visited the sick bay at {timezone.localtime(v.visited_at):%d %b %H:%M} '
                                                   f'({v.complaint}). Outcome: {v.get_outcome_display()}.')[:480], user=request.user)
                v.parent_notified = True
        v.save()
        messages.success(request, 'Visit recorded' + ('; parent notified.' if v.parent_notified else '.'))
        return redirect('health_visits')
    q = (request.GET.get('q') or '').strip()
    qs = _student_q(SickBayVisit.objects.select_related('student', 'student__class_level'), q)
    flagged = {p.student_id: p for p in HealthProfile.objects.all() if p.flagged}
    rows = []
    for v in qs[:400]:
        p = flagged.get(v.student_id)
        alert = badge('Allergy / condition', 'bad') if p else ''
        rows.append([timezone.localtime(v.visited_at).strftime('%d %b %H:%M'), link(reverse('learner_welfare', args=[v.student_id]), v.student.full_name), str(v.student.class_level),
                     v.complaint, f'{v.temperature}' if v.temperature else '—', v.treatment or '—', v.get_outcome_display(), alert])
    today = timezone.localdate()
    all_v = SickBayVisit.objects.all()
    kpis = [('Visits today', all_v.filter(visited_at__date=today).count()), ('This week', all_v.filter(visited_at__date__gte=today - timezone.timedelta(days=today.weekday())).count()),
            ('Sent home (30 days)', all_v.filter(outcome='HOME', visited_at__date__gte=today - timezone.timedelta(days=30)).count()),
            ('Learners with alerts', len(flagged), '#dc2626')]
    return page(request, kicker='Health', title='Sick bay', intro='Confidential: only staff with health permission can see this page.', nav=H_NAV, active='health_visits', kpis=kpis,
                extra_html=_search_bar(q), table={'headers': ['When', 'Learner', 'Class', 'Complaint', '°C', 'Treatment', 'Outcome', ''], 'rows': rows, 'empty': 'No visits recorded.'},
                form=form, form_title='Record a sick-bay visit', form_submit='Save visit')


@permission_required('health.view')
def health_profiles(request):
    can = request_has_permission(request, 'health.manage')
    edit = HealthProfile.objects.filter(pk=request.GET.get('edit') or 0).first()
    form = ProfileForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can and form.is_valid():
        p = form.save()
        messages.success(request, f'Health profile for {p.student.full_name} saved.')
        return redirect('health_profiles')
    q = (request.GET.get('q') or '').strip()
    qs = _student_q(HealthProfile.objects.select_related('student', 'student__class_level'), q).order_by('student__last_name')
    if request.GET.get('flagged'):
        qs = qs.exclude(allergies='', conditions='', medication='')
    rows = [[link(reverse('learner_welfare', args=[p.student_id]), p.student.full_name), str(p.student.class_level), p.blood_group or '—', p.allergies or '—',
             p.conditions or '—', p.medication or '—', f'{p.emergency_contact} {p.emergency_phone}'.strip() or '—', button(f'?edit={p.pk}', 'Edit') if can else ''] for p in qs]
    return page(request, kicker='Health', title='Health profiles', intro='Allergies, chronic conditions, medication and emergency contacts. Shown to the nurse when recording visits.',
                nav=H_NAV, active='health_profiles', extra_html=_search_bar(q, '<label class="small d-flex align-items-center gap-1"><input type="checkbox" name="flagged" value="1" '
                                                                                   + ('checked' if request.GET.get('flagged') else '') + '> With alerts only</label>'),
                table={'headers': ['Learner', 'Class', 'Blood', 'Allergies', 'Conditions', 'Medication', 'Emergency contact', ''], 'rows': rows, 'empty': 'No health profiles yet.'},
                form=form, form_title=f'Edit {edit.student.full_name}' if edit else 'Add a health profile', form_submit='Save profile')


# ------------------------------------------------------------------ clubs
class ClubForm(forms.ModelForm):
    class Meta:
        model = Club
        fields = ['name', 'kind', 'patron', 'assistant_patrons', 'meeting', 'description', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['patron'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        self.fields['assistant_patrons'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        style(self)
        self.fields['assistant_patrons'].widget.attrs['size'] = 5

    def clean(self):
        c = super().clean()
        if c.get('patron') and c.get('assistant_patrons') and c['patron'] in c['assistant_patrons']:
            self.add_error('assistant_patrons', 'The main patron is already selected; pick other teachers here.')
        return c


class MembersForm(forms.Form):
    students = forms.ModelMultipleChoiceField(queryset=Student.objects.none(), label='Learners', help_text='Hold Ctrl (or long-press on a phone) to pick several.')
    role = forms.ChoiceField(choices=ClubMember.ROLE, initial='MEMBER')

    def __init__(self, club, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['students'].queryset = _students().exclude(club_memberships__club=club)
        self.fields['students'].widget.attrs['size'] = 10
        style(self)


class ActivityForm(forms.ModelForm):
    class Meta:
        model = ClubActivity
        fields = ['date', 'title', 'attendees', 'notes']
        widgets = {'date': DateInput()}
        labels = {'attendees': 'Members who attended'}

    def __init__(self, *a, club=None, **kw):
        super().__init__(*a, **kw)
        qs = Student.objects.filter(club_memberships__club=club).order_by('last_name', 'first_name') if club else Student.objects.none()
        self.fields['attendees'].queryset = qs
        self.fields['attendees'].widget = forms.CheckboxSelectMultiple()
        self.fields['attendees'].queryset = qs
        self.fields['attendees'].required = False
        self.fields['attendees'].help_text = 'Tick who came. Leave all unticked if you did not take attendance.'
        style(self)


@permission_required('clubs.view')
def club_list(request):
    can = request_has_permission(request, 'clubs.manage')
    edit = Club.objects.filter(pk=request.GET.get('edit') or 0).first()
    form = ClubForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can and form.is_valid():
        c = form.save()
        messages.success(request, f'{c.name} saved.')
        return redirect('club_detail', pk=c.pk)
    clubs = Club.objects.select_related('patron').prefetch_related('assistant_patrons').annotate(n=Count('members', distinct=True), a=Count('activities', distinct=True))
    rows = [[link(reverse('club_detail', args=[c.pk]), c.name, 'fw-semibold'), c.get_kind_display(), ', '.join(c.patron_names) or '—', c.meeting or '—', c.n, c.a,
             badge('Active', 'ok') if c.active else badge('Inactive'), button(f'?edit={c.pk}', 'Edit') if can else ''] for c in clubs]
    in_club = ClubMember.objects.values('student').distinct().count()
    active_students = Student.objects.filter(status='ACTIVE').count()
    kpis = [('Clubs & societies', clubs.count()), ('Learners in a club', in_club), ('Not in any club', max(active_students - in_club, 0)),
            ('Activities this term', ClubActivity.objects.filter(date__gte=timezone.localdate() - timezone.timedelta(days=100)).count())]
    return page(request, kicker='Co-curricular', title='Clubs & societies', nav=C_NAV, active='club_list', kpis=kpis,
                table={'headers': ['Club', 'Type', 'Patron', 'Meets', 'Members', 'Activities', 'Status', ''], 'rows': rows, 'numeric': {4, 5}, 'empty': 'No clubs yet.'},
                form=form, form_title=f'Edit {edit.name}' if edit else 'Add a club / society', form_submit='Save')


@permission_required('clubs.view')
def club_detail(request, pk):
    club = get_object_or_404(Club.objects.select_related('patron'), pk=pk)
    can = request_has_permission(request, 'clubs.manage')
    mform = MembersForm(club, request.POST if request.POST.get('form') == 'members' else None) if can else None
    aform = ActivityForm(request.POST if request.POST.get('form') == 'activity' else None, club=club) if can else None
    if request.method == 'POST' and can:
        if request.POST.get('remove'):
            ClubMember.objects.filter(pk=request.POST['remove'], club=club).delete()
            messages.success(request, 'Member removed.')
            return redirect('club_detail', pk=club.pk)
        if request.POST.get('form') == 'members' and mform.is_valid():
            for s in mform.cleaned_data['students']:
                ClubMember.objects.get_or_create(club=club, student=s, defaults={'role': mform.cleaned_data['role']})
            messages.success(request, f'{len(mform.cleaned_data["students"])} member(s) added.')
            return redirect('club_detail', pk=club.pk)
        if request.POST.get('form') == 'activity' and aform.is_valid():
            a = aform.save(commit=False)
            a.club = club
            a.attendance = len(aform.cleaned_data.get('attendees') or []) or None
            a.save()
            aform.save_m2m()
            messages.success(request, 'Activity recorded.')
            return redirect('club_detail', pk=club.pk)
    csrf = get_token(request)
    members = club.members.select_related('student', 'student__class_level', 'student__stream')
    taken = list(club.activities.filter(attendees__isnull=False).distinct().values_list('pk', flat=True))
    attended = {}
    for sid in ClubActivity.attendees.through.objects.filter(clubactivity_id__in=taken).values_list('student_id', flat=True):
        attended[sid] = attended.get(sid, 0) + 1
    def rate(sid):
        if not taken:
            return '—'
        n = attended.get(sid, 0)
        return f'{n}/{len(taken)} ({n * 100 // len(taken)}%)'
    m_rows = [[m.student.full_name, m.student.admission_number, f'{m.student.class_level} {m.student.stream or ""}', m.get_role_display(), m.joined.strftime('%d %b %Y'),
               rate(m.student_id), post_button('', 'Remove', csrf, 'btn btn-link btn-sm text-danger', 'Remove from club?', {'remove': m.pk}) if can else ''] for m in members]
    total_members = members.count()
    a_rows = [[a.date.strftime('%d %b %Y'), a.title, (f'{a.attendance}' + (f' of {total_members}' if total_members else '')) if a.attendance is not None else '—', a.notes[:120]]
              for a in club.activities.all()]
    side = ''
    if can:
        def render_form(f, title, key, submit):
            fields = ''.join(f'<div><label class="form-label small fw-semibold mb-1">{fld.label}</label>'
                             + (f'<div style="max-height:220px;overflow:auto;border:1px solid var(--es-line,#e2e8f0);border-radius:8px;padding:6px 10px" class="small">{fld}</div>' if fld.name == 'attendees' else str(fld))
                             + f'{"<div class=form-text>" + str(fld.help_text) + "</div>" if fld.help_text else ""}'
                             + ''.join(f'<div class="text-danger small">{escape(e)}</div>' for e in fld.errors) + '</div>' for fld in f)
            return (f'<form method="post" class="es-card mb-3"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="form" value="{key}">'
                    f'<div class="es-card-head"><h2>{title}</h2></div><div class="es-card-body d-grid gap-2">{fields}<div><button class="btn btn-primary">{submit}</button></div></div></form>')
        side = render_form(mform, 'Add members', 'members', 'Add') + render_form(aform, 'Record an activity', 'activity', 'Save activity')
    pn = club.patron_names
    return page(request, kicker='Co-curricular', title=club.name, intro=f'{club.get_kind_display()} · patron{"s" if len(pn) > 1 else ""} {", ".join(pn) if pn else "not set"}'
                + (f' · meets {escape(club.meeting)}' if club.meeting else ''), nav=C_NAV, active='club_list',
                actions=[(reverse('club_list') + f'?edit={club.pk}', 'Edit club'), (reverse('report_view', args=['club_members']) + f'?club={club.pk}', 'Membership report')],
                tables=[{'title': f'Members ({total_members})', 'headers': ['Learner', 'Adm', 'Class', 'Role', 'Joined', 'Attendance', ''], 'rows': m_rows, 'empty': 'No members yet.'},
                        {'title': 'Activities', 'headers': ['Date', 'Activity', 'Attendance', 'Notes'], 'rows': a_rows, 'numeric': {2}, 'empty': 'No activities recorded.'}],
                side_html=side)


# ------------------------------------------------------------------ learner record
@permission_required('students.view')
def learner_welfare(request, pk):
    s = get_object_or_404(Student.objects.select_related('class_level', 'stream'), pk=pk)
    tables = []
    if request_has_permission(request, 'discipline.view'):
        tables.append({'title': 'Discipline', 'headers': ['Date', 'Category', 'Severity', 'Action', 'Status'],
                       'rows': [[link(reverse('discipline_case', args=[c.pk]), c.date.strftime('%d %b %Y')), c.get_category_display(), c.get_severity_display(),
                                 c.get_action_display() or '—', c.get_status_display()] for c in s.discipline_cases.all()], 'empty': 'Clean record.'})
    if request_has_permission(request, 'health.view'):
        p = HealthProfile.objects.filter(student=s).first()
        tables.append({'title': 'Health', 'headers': ['Item', 'Detail'], 'rows': [[k, v or '—'] for k, v in (
            [('Blood group', p.blood_group), ('Allergies', p.allergies), ('Conditions', p.conditions), ('Medication', p.medication), ('SHA / insurance', p.insurance),
             ('Emergency contact', f'{p.emergency_contact} {p.emergency_phone}'.strip())] if p else [])], 'empty': 'No health profile.'})
        tables.append({'title': 'Sick-bay visits', 'headers': ['When', 'Complaint', 'Treatment', 'Outcome'],
                       'rows': [[timezone.localtime(v.visited_at).strftime('%d %b %Y %H:%M'), v.complaint, v.treatment or '—', v.get_outcome_display()] for v in s.sickbay_visits.all()[:30]],
                       'empty': 'No visits.'})
    if request_has_permission(request, 'clubs.view'):
        tables.append({'title': 'Clubs', 'headers': ['Club', 'Role', 'Since'], 'rows': [[m.club.name, m.get_role_display(), m.joined.strftime('%d %b %Y')] for m in s.club_memberships.select_related('club')],
                       'empty': 'Not in any club.'})
    if request_has_permission(request, 'boarding.view'):
        from boarding.models import Allocation, Exeat
        a = Allocation.objects.filter(student=s, active=True).select_related('hostel', 'room').first()
        tables.append({'title': 'Boarding', 'headers': ['Hostel', 'Room', 'Bed', 'Exeats this year'],
                       'rows': [[a.hostel.name, a.room.name if a.room else '—', a.bed or '—', Exeat.objects.filter(student=s, leave_at__year=timezone.now().year).count()]] if a else [],
                       'empty': 'Day scholar.'})
    if not tables:
        raise Http404
    return page(request, kicker='Learner record', title=s.full_name, intro=f'{s.admission_number} · {s.class_level} {s.stream or ""}',
                actions=[(reverse('student_detail', args=[s.pk]), 'Learner profile')], tables=tables)
