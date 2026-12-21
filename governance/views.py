"""Staff appraisals, data-protection requests and the school activity log."""
import csv
import json
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseForbidden
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import mark_safe

from school.access_control import permission_required, request_has_permission
from school.models import StaffMember, Student, AuditEvent
from school.simple_page import page, style, badge, link, button, post_button, DateInput
from .models import AppraisalCycle, AppraisalCriterion, Appraisal, AppraisalScore, DataRequest

APP_NAV = [('appraisals_home', 'Appraisals')]
DP_NAV = [('data_requests', 'Data requests'), ('activity_log', 'Activity log')]

DEFAULT_CRITERIA = [('Teaching and learning', 'Lesson preparation, delivery and learner progress', 3), ('Assessment and records', 'Marking, feedback, schemes of work and records kept up to date', 2),
                    ('Professional conduct', 'Punctuality, attendance, dress and integrity', 2), ('Teamwork and communication', 'Works well with colleagues, learners and parents', 2),
                    ('Co-curricular contribution', 'Clubs, sports, duties and school activities', 1), ('Learner welfare and discipline', 'Care for learners, guidance and classroom management', 2)]


def score_band(score):
    return ('Outstanding' if score >= Decimal('4.5') else 'Very good' if score >= Decimal('3.5') else 'Satisfactory' if score >= Decimal('2.5')
            else 'Needs improvement' if score >= Decimal('1.5') else 'Unsatisfactory')


def weighted(scores):
    rated = [(s.rating, s.criterion.weight) for s in scores if s.rating]
    tw = sum(w for _, w in rated)
    return (Decimal(sum(r * w for r, w in rated)) / Decimal(tw)).quantize(Decimal('0.01')) if tw else None


def _rating(request, key):
    v = request.POST.get(key)
    return int(v) if v in ('1', '2', '3', '4', '5') else None


def _can_see(request, ap):
    me = StaffMember.objects.filter(user=request.user).first()
    return request_has_permission(request, 'appraisals.manage') or (me is not None and ap.staff_id == me.pk)


# ================================================================== appraisals
class CycleForm(forms.ModelForm):
    class Meta:
        model = AppraisalCycle
        fields = ['name', 'start_date', 'end_date']
        widgets = {'start_date': DateInput(), 'end_date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)


@permission_required('appraisals.view')
def appraisals_home(request):
    manage = request_has_permission(request, 'appraisals.manage')
    me = StaffMember.objects.filter(user=request.user).first()
    form = CycleForm(request.POST or None) if manage else None
    if request.method == 'POST' and manage and form.is_valid():
        with transaction.atomic():
            c = form.save(commit=False)
            c.created_by = request.user
            c.save()
            AppraisalCriterion.objects.bulk_create([AppraisalCriterion(school=c.school, cycle=c, name=n, description=d, weight=w, order=i + 1) for i, (n, d, w) in enumerate(DEFAULT_CRITERIA)])
        messages.success(request, 'Appraisal cycle created with standard criteria. Start appraisals for staff when you are ready.')
        return redirect('appraisal_cycle', pk=c.pk)
    mine = Appraisal.objects.filter(staff=me).select_related('cycle') if me else Appraisal.objects.none()
    my_rows = [[link(reverse('appraisal_detail', args=[a.pk]), a.cycle.name), badge(a.get_status_display(), {'SELF': 'warn', 'REVIEW': 'info', 'REVIEWED': 'warn', 'DONE': 'ok'}[a.status]), a.band or '—'] for a in mine]
    tables = [{'title': 'My appraisals', 'headers': ['Cycle', 'Status', 'Result'], 'rows': my_rows, 'empty': 'You have no appraisals yet.'}]
    if manage:
        rows = [[link(reverse('appraisal_cycle', args=[c.pk]), c.name), f'{c.start_date:%d %b %Y} – {c.end_date:%d %b %Y}', c.appraisals.count(), c.appraisals.filter(status='DONE').count(), badge(c.get_status_display(), 'ok' if c.status == 'OPEN' else 'muted')] for c in AppraisalCycle.objects.all()]
        tables.append({'title': 'Appraisal cycles', 'headers': ['Cycle', 'Period', 'Staff', 'Completed', 'Status'], 'rows': rows, 'numeric': {2, 3}, 'empty': 'No cycles yet.'})
    return page(request, kicker='Staff', title='Appraisals', intro='Structured, fair staff appraisal: self-assessment, appraiser rating, agreed targets and the staff member\'s own response.', nav=APP_NAV, active='appraisals_home',
                tables=tables, form=form, form_title='New appraisal cycle', form_submit='Create cycle')


@permission_required('appraisals.manage')
def appraisal_cycle(request, pk):
    c = get_object_or_404(AppraisalCycle, pk=pk)
    if request.method == 'POST':
        act = request.POST.get('action')
        if act == 'start':
            have = set(c.appraisals.values_list('staff_id', flat=True))
            new = [Appraisal(school=c.school, cycle=c, staff=s, appraiser=request.user) for s in StaffMember.objects.filter(active=True) if s.pk not in have]
            Appraisal.objects.bulk_create(new)
            messages.success(request, f'Appraisals started for {len(new)} staff member(s).')
        elif act in ('close', 'open'):
            c.status = 'CLOSED' if act == 'close' else 'OPEN'
            c.save(update_fields=['status', 'updated_at'])
        return redirect('appraisal_cycle', pk=c.pk)
    rows = [[link(reverse('appraisal_detail', args=[a.pk]), a.staff.full_name), a.staff.role, badge(a.get_status_display(), {'SELF': 'warn', 'REVIEW': 'info', 'REVIEWED': 'warn', 'DONE': 'ok'}[a.status]),
             str(a.overall_score) if a.overall_score else '—', a.band or '—'] for a in c.appraisals.select_related('staff')]
    csrf = get_token(request)
    side = mark_safe(f'<div class="es-card mb-3"><div class="es-card-body d-flex gap-2 flex-wrap"><form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="action" value="start"><button class="btn btn-primary btn-sm">Start appraisals for all active staff</button></form>'
                     f'<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="action" value="{"close" if c.status == "OPEN" else "open"}"><button class="btn btn-soft btn-sm">{"Close cycle" if c.status == "OPEN" else "Reopen"}</button></form></div></div>')
    crit = ', '.join(f'{x.name} (×{x.weight})' for x in c.criteria.all())
    return page(request, kicker='Appraisal cycle', title=c.name, intro=f'Criteria: {crit}', nav=APP_NAV, active='appraisals_home', side_html=side,
                kpis=[('Staff', c.appraisals.count()), ('Completed', c.appraisals.filter(status='DONE').count()), ('Awaiting you', c.appraisals.filter(status='REVIEW').count())],
                table={'headers': ['Staff member', 'Role', 'Status', 'Score', 'Result'], 'rows': rows, 'empty': 'Press “Start appraisals” to create one for every active staff member.'})


@permission_required('appraisals.view')
def appraisal_detail(request, pk):
    ap = get_object_or_404(Appraisal.objects.select_related('cycle', 'staff'), pk=pk)
    if not _can_see(request, ap):
        return HttpResponseForbidden('Appraisals are private to the staff member and the appraisers.')
    manage = request_has_permission(request, 'appraisals.manage')
    me = StaffMember.objects.filter(user=request.user).first()
    is_self = bool(me and me.pk == ap.staff_id)
    crits = list(ap.cycle.criteria.all())
    scores = {s.criterion_id: s for s in ap.scores.all()}
    closed = ap.cycle.status == 'CLOSED'
    if request.method == 'POST' and not closed:
        act = request.POST.get('action')
        if act == 'self' and is_self and ap.status in ('SELF', 'REVIEW'):
            for c in crits:
                r = _rating(request, f'r{c.pk}')
                if r:
                    AppraisalScore.objects.update_or_create(appraisal=ap, criterion=c, defaults={'school': ap.school, 'self_rating': r, 'self_comment': (request.POST.get(f'c{c.pk}') or '')[:300]})
            ap.self_comments = (request.POST.get('self_comments') or '')[:3000]
            ap.status = 'REVIEW'
            ap.save()
            messages.success(request, 'Your self-assessment was submitted to your appraiser.')
        elif act == 'review' and manage and not is_self and ap.status in ('REVIEW', 'SELF', 'REVIEWED'):
            missing = [c.name for c in crits if not _rating(request, f'm{c.pk}')]
            if missing:
                messages.error(request, 'Rate every criterion from 1 to 5. Missing: ' + ', '.join(missing))
                return redirect('appraisal_detail', pk=ap.pk)
            for c in crits:
                AppraisalScore.objects.update_or_create(appraisal=ap, criterion=c, defaults={'school': ap.school, 'rating': _rating(request, f'm{c.pk}'), 'comment': (request.POST.get(f'k{c.pk}') or '')[:300]})
            ap.strengths, ap.development_needs, ap.targets, ap.appraiser_comments = [(request.POST.get(k) or '')[:3000] for k in ('strengths', 'development_needs', 'targets', 'appraiser_comments')]
            ap.overall_score = weighted(ap.scores.select_related('criterion'))
            ap.band = score_band(ap.overall_score)
            ap.appraiser, ap.reviewed_at, ap.status = request.user, timezone.now(), 'REVIEWED'
            ap.save()
            AuditEvent.objects.create(user=request.user, action='REVIEW_APPRAISAL', model_name='Appraisal', object_reference=str(ap.pk), details=f'{ap.staff.full_name}: {ap.band}')
            messages.success(request, f'Appraisal reviewed: {ap.overall_score} ({ap.band}).')
        elif act == 'acknowledge' and is_self and ap.status == 'REVIEWED':
            ap.staff_comments = (request.POST.get('staff_comments') or '')[:3000]
            ap.acknowledged_at, ap.status = timezone.now(), 'DONE'
            ap.save()
            messages.success(request, 'Thank you. Your response is recorded and the appraisal is complete.')
        return redirect('appraisal_detail', pk=ap.pk)
    csrf = get_token(request)

    def sel(name, cur=None, disabled=False):
        return f'<select name="{name}" class="form-select form-select-sm" style="width:90px" {"disabled" if disabled else ""}><option value="">–</option>' + ''.join(f'<option value="{n}" {"selected" if cur == n else ""}>{n}</option>' for n in range(1, 6)) + '</select>'
    show_self_form = is_self and ap.status in ('SELF', 'REVIEW') and not closed
    show_review_form = manage and not is_self and ap.status in ('SELF', 'REVIEW', 'REVIEWED') and not closed
    rows = ''
    for c in crits:
        s = scores.get(c.pk)
        rows += (f'<tr><td><strong>{escape(c.name)}</strong> <span class="text-muted small">×{c.weight}</span><div class="small text-muted">{escape(c.description)}</div></td>'
                 f'<td>{sel(f"r{c.pk}", s.self_rating if s else None) if show_self_form else (s.self_rating if s and s.self_rating else "—")}'
                 + (f'<input name="c{c.pk}" class="form-control form-control-sm mt-1" placeholder="Evidence / comment" value="{escape(s.self_comment if s else "")}" maxlength="300">' if show_self_form else (f'<div class="small text-muted">{escape(s.self_comment)}</div>' if s and s.self_comment else '')) + '</td>'
                 f'<td>{sel(f"m{c.pk}", s.rating if s else None) if show_review_form else (s.rating if s and s.rating else "—")}'
                 + (f'<input name="k{c.pk}" class="form-control form-control-sm mt-1" placeholder="Comment" value="{escape(s.comment if s else "")}" maxlength="300">' if show_review_form else (f'<div class="small text-muted">{escape(s.comment)}</div>' if s and s.comment else '')) + '</td></tr>')
    table = f'<div class="table-responsive"><table class="table an-table"><thead><tr><th>Criterion</th><th>Self-assessment (1–5)</th><th>Appraiser (1–5)</th></tr></thead><tbody>{rows}</tbody></table></div>'
    hidden = f'<input type="hidden" name="csrfmiddlewaretoken" value="{csrf}">'

    def ta(name, label, val, editable):
        return (f'<div class="mb-3"><label class="form-label fw-semibold small">{label}</label>' + (f'<textarea name="{name}" rows="3" class="form-control" maxlength="3000">{escape(val)}</textarea>' if editable else f'<div style="white-space:pre-wrap">{escape(val) or "—"}</div>') + '</div>')
    if show_self_form:
        body = f'<form method="post">{hidden}<input type="hidden" name="action" value="self">{table}{ta("self_comments", "Your overall reflection: achievements and challenges", ap.self_comments, True)}<button class="btn btn-primary">Submit self-assessment</button></form>'
    elif show_review_form:
        body = (f'<form method="post">{hidden}<input type="hidden" name="action" value="review">{table}{ta("strengths", "Strengths", ap.strengths, True)}{ta("development_needs", "Areas for development", ap.development_needs, True)}'
                f'{ta("targets", "Agreed targets for the next period", ap.targets, True)}{ta("appraiser_comments", "Appraiser comments", ap.appraiser_comments, True)}<button class="btn btn-primary">Save review</button></form>'
                f'<div class="mt-3"><strong>Staff reflection:</strong><div style="white-space:pre-wrap">{escape(ap.self_comments) or "—"}</div></div>')
    else:
        body = table + ta('', 'Staff reflection', ap.self_comments, False) + ta('', 'Strengths', ap.strengths, False) + ta('', 'Areas for development', ap.development_needs, False) + ta('', 'Agreed targets', ap.targets, False) + ta('', 'Appraiser comments', ap.appraiser_comments, False)
        if is_self and ap.status == 'REVIEWED' and not closed:
            body += (f'<form method="post" class="mt-3">{hidden}<input type="hidden" name="action" value="acknowledge">{ta("staff_comments", "Your response (you may agree or disagree)", ap.staff_comments, True)}<button class="btn btn-primary">Acknowledge and complete</button></form>')
        else:
            body += ta('', 'Staff response', ap.staff_comments, False)
    result = f'<div class="mb-3"><span class="fs-4 fw-bold">{ap.overall_score}</span> <span class="ms-2">{escape(ap.band)}</span></div>' if ap.overall_score else ''
    return page(request, kicker=ap.cycle.name, title=ap.staff.full_name, intro=f'{ap.staff.role}. Status: {ap.get_status_display()}. This appraisal is confidential to the staff member and the appraisers.', nav=APP_NAV, active='appraisals_home',
                extra_html=mark_safe(f'<div class="es-card"><div class="es-card-body">{result}{body}</div></div>'))


# ================================================================== data protection requests
class DataRequestForm(forms.ModelForm):
    class Meta:
        model = DataRequest
        fields = ['kind', 'requester_name', 'requester_contact', 'relationship', 'student', 'details', 'received_on', 'due_on']
        widgets = {'received_on': DateInput(), 'due_on': DateInput(), 'details': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = Student.objects.select_related('class_level').order_by('last_name')
        style(self)

    def clean(self):
        d = super().clean()
        if d.get('received_on') and d.get('due_on') and d['due_on'] < d['received_on']:
            self.add_error('due_on', 'The response date cannot be before the request was received.')
        return d


@permission_required('dataprotection.manage')
def data_requests(request):
    today = timezone.localdate()
    form = DataRequestForm(request.POST or None, initial={'received_on': today, 'due_on': today + timedelta(days=14)})
    if request.method == 'POST' and form.is_valid():
        r = form.save(commit=False)
        r.handled_by = request.user
        r.save()
        AuditEvent.objects.create(user=request.user, action='DATA_REQUEST_LOGGED', model_name='DataRequest', object_reference=str(r.pk), details=r.get_kind_display())
        messages.success(request, 'Request logged.')
        return redirect('data_request_detail', pk=r.pk)
    rows, open_n, late = [], 0, 0
    for r in DataRequest.objects.select_related('student'):
        is_open = r.status in ('RECEIVED', 'PROGRESS')
        overdue = is_open and r.due_on < today
        open_n += is_open
        late += overdue
        rows.append([link(reverse('data_request_detail', args=[r.pk]), r.requester_name), r.get_kind_display().split(':')[0], r.student.full_name if r.student else '—', r.received_on.strftime('%d %b %Y'),
                     badge(f'Overdue since {r.due_on:%d %b}', 'bad') if overdue else r.due_on.strftime('%d %b %Y'), badge(r.get_status_display(), {'RECEIVED': 'warn', 'PROGRESS': 'info', 'DONE': 'ok', 'REFUSED': 'muted'}[r.status])])
    return page(request, kicker='Data protection', title='Data requests', intro='People can ask to see, correct or delete the personal data the school holds about them or their child. Log each request, check who is asking, and record the outcome.',
                nav=DP_NAV, active='data_requests', kpis=[('Open requests', open_n), ('Overdue', late, '#dc2626' if late else None)],
                table={'headers': ['Requester', 'Type', 'About learner', 'Received', 'Respond by', 'Status'], 'rows': rows, 'empty': 'No requests logged.'}, form=form, form_title='Log a request', form_submit='Log request')


def learner_export(student):
    from school.models import AttendanceRecord, Mark, FeeCharge, Payment
    return {
        'learner': {'admission_number': student.admission_number, 'name': student.full_name, 'date_of_birth': str(student.date_of_birth or ''), 'gender': student.gender, 'class': str(student.class_level),
                    'admission_date': str(student.admission_date), 'status': student.status, 'notes': student.notes},
        'guardians': [{'name': g.full_name, 'relationship': g.relationship, 'phone': g.phone, 'email': g.email, 'address': g.address} for g in student.guardians.all()],
        'attendance': [{'date': str(a.date), 'status': a.status, 'reason': a.reason} for a in AttendanceRecord.objects.filter(student=student)],
        'marks': [{'exam': m.examination.name, 'subject': m.subject.name, 'score': str(m.score)} for m in Mark.objects.filter(student=student).select_related('examination', 'subject')],
        'fee_charges': [{'item': c.fee_item.name, 'amount': str(c.amount), 'due': str(c.due_date or '')} for c in FeeCharge.objects.filter(student=student).select_related('fee_item')],
        'payments': [{'receipt': p.receipt_number, 'amount': str(p.amount), 'date': str(p.payment_date), 'method': p.method, 'status': p.status} for p in Payment.objects.filter(student=student)],
        'note': 'Health, discipline and counselling records are held separately and are released only after review by the principal.',
    }


@permission_required('dataprotection.manage')
def data_request_detail(request, pk):
    r = get_object_or_404(DataRequest.objects.select_related('student'), pk=pk)
    if request.GET.get('export') == 'json' and r.student and r.kind in ('ACCESS', 'PORTABILITY'):
        if not r.identity_verified:
            messages.error(request, 'Confirm the requester\'s identity before exporting data.')
            return redirect('data_request_detail', pk=r.pk)
        AuditEvent.objects.create(user=request.user, action='DATA_EXPORT', model_name='Student', object_reference=str(r.student_id), details=f'Request #{r.pk}')
        resp = HttpResponse(json.dumps(learner_export(r.student), indent=2), content_type='application/json')
        resp['Content-Disposition'] = f'attachment; filename="learner_data_{r.student.admission_number}.json"'
        return resp
    if request.method == 'POST':
        r.identity_verified = request.POST.get('identity_verified') == '1'
        status = request.POST.get('status')
        if status in dict(DataRequest.STATUS):
            r.status = status
        r.outcome = (request.POST.get('outcome') or '')[:3000]
        if r.status in ('DONE', 'REFUSED') and not r.completed_on:
            if r.status == 'REFUSED' and not r.outcome.strip():
                messages.error(request, 'Give the reason when declining a request.')
                return redirect('data_request_detail', pk=r.pk)
            r.completed_on = timezone.localdate()
        r.handled_by = request.user
        r.save()
        AuditEvent.objects.create(user=request.user, action='DATA_REQUEST_UPDATED', model_name='DataRequest', object_reference=str(r.pk), details=f'{r.status}; identity verified: {r.identity_verified}')
        messages.success(request, 'Request updated.')
        return redirect('data_request_detail', pk=r.pk)
    opts = ''.join(f'<option value="{k}" {"selected" if r.status == k else ""}>{v}</option>' for k, v in DataRequest.STATUS)
    html = (f'<form method="post" class="es-card"><div class="es-card-body d-grid gap-3"><input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">'
            f'<label><input type="checkbox" name="identity_verified" value="1" {"checked" if r.identity_verified else ""}> I have verified the requester\'s identity or authority</label>'
            f'<div><label class="form-label small fw-semibold">Status</label><select name="status" class="form-select" style="max-width:260px">{opts}</select></div>'
            f'<div><label class="form-label small fw-semibold">Outcome / reason</label><textarea name="outcome" rows="3" class="form-control">{escape(r.outcome)}</textarea></div><div><button class="btn btn-primary">Save</button></div></div></form>')
    actions = [('?export=json', 'Export learner data (JSON)', 'btn btn-soft btn-sm')] if r.student and r.kind in ('ACCESS', 'PORTABILITY') else []
    return page(request, kicker='Data request', title=f'{r.get_kind_display().split(":")[0]} · {r.requester_name}', intro=f'{r.relationship or "—"} · {r.requester_contact or "no contact given"}. Received {r.received_on:%d %b %Y}, respond by {r.due_on:%d %b %Y}. {r.details}',
                nav=DP_NAV, active='data_requests', actions=actions, extra_html=mark_safe(html))


# ================================================================== activity log
@permission_required('auditlog.view')
def activity_log(request):
    qs = AuditEvent.objects.select_related('user').order_by('-created_at')
    q = (request.GET.get('q') or '').strip()
    user = (request.GET.get('user') or '').strip()
    start, end = request.GET.get('start'), request.GET.get('end')
    if q:
        qs = qs.filter(Q(action__icontains=q) | Q(details__icontains=q) | Q(model_name__icontains=q) | Q(object_reference__icontains=q))
    if user:
        qs = qs.filter(user__username__icontains=user)
    try:
        if start:
            qs = qs.filter(created_at__date__gte=timezone.datetime.strptime(start, '%Y-%m-%d').date())
        if end:
            qs = qs.filter(created_at__date__lte=timezone.datetime.strptime(end, '%Y-%m-%d').date())
    except ValueError:
        pass
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = 'attachment; filename="activity_log.csv"'
        w = csv.writer(resp)
        w.writerow(['When', 'User', 'Action', 'Record', 'Details', 'IP address'])
        for e in qs[:20000]:
            w.writerow([e.created_at.strftime('%Y-%m-%d %H:%M:%S'), e.user.get_username() if e.user else '', e.action, f'{e.model_name} {e.object_reference}'.strip(), e.details, e.ip_address or ''])
        return resp
    rows = [[timezone.localtime(e.created_at).strftime('%d %b %Y %H:%M'), e.user.get_username() if e.user else '—', e.action, f'{e.model_name} {e.object_reference}'.strip() or '—', (e.details[:140] + '…') if len(e.details) > 140 else e.details or '—'] for e in qs[:300]]
    bar = (f'<form method="get" class="es-card es-card-body d-flex gap-2 flex-wrap align-items-end mb-3 no-print"><div><label class="small d-block">Search</label><input name="q" value="{escape(q)}" class="form-control form-control-sm"></div>'
           f'<div><label class="small d-block">User</label><input name="user" value="{escape(user)}" class="form-control form-control-sm"></div>'
           f'<div><label class="small d-block">From</label><input type="date" name="start" value="{escape(start or "")}" class="form-control form-control-sm"></div>'
           f'<div><label class="small d-block">To</label><input type="date" name="end" value="{escape(end or "")}" class="form-control form-control-sm"></div><button class="btn btn-sm btn-soft">Filter</button></form>')
    return page(request, kicker='Data protection', title='Activity log', intro='Who did what and when: payments, edits, exports and sign-ins. The log cannot be edited. Showing the latest 300 matches.', nav=DP_NAV, active='activity_log',
                actions=[(f'?export=csv&q={q}&user={user}&start={start or ""}&end={end or ""}', 'Export CSV', 'btn btn-soft btn-sm')], extra_html=mark_safe(bar),
                table={'headers': ['When', 'User', 'Action', 'Record', 'Details'], 'rows': rows, 'empty': 'Nothing matches.'})
