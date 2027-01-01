"""Security settings (two-step sign-in), school backups, and the scheduled-jobs endpoint."""
import hmac
import os
import threading

from django import forms
from django.contrib import messages
from django.db import close_old_connections
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission, ROLE_SPECS
from school.models import SchoolMembership, SchoolRole, StaffMember, AuditEvent
from school.simple_page import page, style, badge, post_button
from .models import TwoFactorPolicy, BackupArchive
from . import twofactor, backups
from django.utils.safestring import mark_safe

NAV = [('security_settings', 'Sign-in security'), ('backup_list', 'Backups')]


class PolicyForm(forms.ModelForm):
    always = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple, required=False, label='A code at EVERY sign-in')
    frequent = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple, required=False, label='A code regularly (see hours below)')
    stepup = forms.MultipleChoiceField(widget=forms.CheckboxSelectMultiple, required=False, label='A code for EVERY financial transaction')

    class Meta:
        model = TwoFactorPolicy
        fields = ['enabled', 'frequent_hours', 'others_days', 'app_session_hours']

    def __init__(self, *a, school=None, **kw):
        super().__init__(*a, **kw)
        choices = [(r.code, r.name) for r in SchoolRole.objects.filter(school=school).exclude(code__in=['student', 'guardian']).order_by('name')]
        for name, attr in (('always', 'always_roles'), ('frequent', 'frequent_roles'), ('stepup', 'stepup_roles')):
            self.fields[name].choices = choices
            self.fields[name].initial = getattr(self.instance, attr)
        self.fields['frequent_hours'].help_text = '84 hours = about twice a week.'
        self.fields['others_days'].help_text = 'Applies to all other staff and to parents. 30 = once a month.'
        style(self)
        for name in ('always', 'frequent', 'stepup'):
            self.fields[name].widget.attrs.pop('class', None)
        self.order_fields(['enabled', 'always', 'frequent', 'frequent_hours', 'others_days', 'stepup', 'app_session_hours'])

    def clean(self):
        cd = super().clean()
        if not 1 <= (cd.get('frequent_hours') or 0) <= 720:
            self.add_error('frequent_hours', 'Use 1 to 720 hours.')
        if (cd.get('others_days') or 0) > 90:
            self.add_error('others_days', 'Use 0 to 90 days.')
        if not 1 <= (cd.get('app_session_hours') or 0) <= 72:
            self.add_error('app_session_hours', 'Use 1 to 72 hours.')
        both = set(cd.get('always') or []) & set(cd.get('frequent') or [])
        if both:
            self.add_error('frequent', 'A role ticked for "every sign-in" cannot also be in the regular list.')
        return cd

    def save(self, commit=True):
        self.instance.always_roles = list(self.cleaned_data.get('always') or [])
        self.instance.frequent_roles = list(self.cleaned_data.get('frequent') or [])
        self.instance.stepup_roles = list(self.cleaned_data.get('stepup') or [])
        return super().save(commit)


@permission_required('school.settings')
def security_settings(request):
    school = request.current_school
    pol = TwoFactorPolicy.for_school(school)
    form = PolicyForm(request.POST or None, instance=pol, school=school)
    if request.method == 'POST' and form.is_valid():
        form.save()
        AuditEvent.objects.create(user=request.user, action='2FA_POLICY', model_name='TwoFactorPolicy', object_reference=str(pol.pk),
                                  details=f'enabled={pol.enabled}; always={pol.always_roles}; frequent={pol.frequent_roles}/{pol.frequent_hours}h; '
                                          f'others={pol.others_days}d; stepup={pol.stepup_roles}')
        messages.success(request, 'Sign-in security settings saved.')
        return redirect('security_settings')
    gateway = twofactor.sms_configured()
    rows = []
    for m in SchoolMembership.objects.filter(school=school, is_active=True).select_related('user').prefetch_related('roles').order_by('user__username'):
        codes = {r.code for r in m.roles.all()}
        rule = twofactor._role_rule(pol, codes, app=False)
        phone = twofactor.phone_for(m.user)
        rows.append([m.user.get_full_name() or m.user.username, m.user.username, ', '.join(r.name for r in m.roles.all()),
                     twofactor.describe(rule) + (' + each transaction' if codes & set(pol.stepup_roles) else ''),
                     twofactor.hint(phone) if phone else badge('No phone — add one in Users & roles', 'warn'),
                     badge('Protected', 'ok') if (phone and rule is not None and gateway) else badge('Password only', 'muted')])
    intro = ('After the password, people get a 6-digit code by SMS. Defaults: the <b>Principal</b> at every sign-in and for every financial '
             'transaction, the <b>Bursar</b> twice a week, everyone else (parents too) once a month. Codes expire after 5 minutes and allow 5 tries. ')
    intro += ('<b class="text-success">SMS gateway connected.</b>' if gateway else
              '<b class="text-danger">SMS gateway not connected</b> — codes cannot be sent, so sign-in stays password-only until Africa\'s Talking is set up.')
    return page(request, kicker='Security', title='Sign-in security', intro=mark_safe(intro), nav=NAV, active='security_settings', form=form,
                form_title='Settings', form_note='Codes go to the "Phone for sign-in codes" set in Users & roles, else the phone on the linked staff or parent record.',
                table={'title': 'Staff accounts', 'headers': ['Name', 'Username', 'Roles', 'Code needed', 'Phone', 'Status'], 'rows': rows,
                       'empty': 'No staff accounts yet.'})


@permission_required('backup.manage')
def backup_list(request):
    school = request.current_school
    csrf = get_token(request)
    if request.method == 'POST' and request.POST.get('make'):
        arch = backups.store(school, 'MANUAL', request.user)
        messages.success(request, f'Backup made: {arch.records:,} records ({arch.size / 1024:,.0f} KB).')
        return redirect('backup_list')
    rows = [[timezone.localtime(a.created_at).strftime('%a %d %b %Y, %H:%M'), a.get_trigger_display(), f'{a.records:,}', f'{a.size / 1024:,.0f} KB',
             f'<a class="btn btn-sm btn-soft" href="{reverse("backup_download", args=[a.pk])}">Download</a>']
            for a in BackupArchive.objects.defer('data')]
    from django.utils.safestring import mark_safe
    rows = [r[:-1] + [mark_safe(r[-1])] for r in rows]
    side = ('<div class="es-card es-card-body mb-3"><div class="fw-semibold mb-1">Make a backup now</div><div class="small muted mb-2">Saved here (the latest '
            f'{backups.keep_count()} are kept) and ready to download.</div>' +
            post_button(reverse('backup_list'), 'Back up now', csrf, cls='btn btn-primary w-100', fields={'make': '1'}) + '</div>'
            '<div class="es-card es-card-body small"><div class="fw-semibold mb-1">What is inside</div><ul class="ps-3 mb-0"><li><b>lists/</b> learners, parents, '
            'staff and fee balances as CSV for Excel.</li><li><b>data/</b> every record (JSON) so esedu support can restore the school.</li>'
            '<li>Photos and uploaded documents are not included.</li></ul><div class="mt-2 text-danger">Keep downloads private — they contain learners\' and parents\' personal data.</div></div>')
    return page(request, kicker='Security', title='Backups', nav=NAV, active='backup_list',
                intro='A backup of the whole school is made automatically every night. Download one regularly and keep it somewhere safe (for example a flash disk in the office safe).',
                table={'title': 'Saved backups', 'headers': ['Made', 'How', 'Records', 'Size', ''], 'rows': rows, 'numeric': {2, 3},
                       'empty': 'No backup yet. Make the first one now.'}, side_html=side)


@permission_required('backup.manage')
def backup_download(request, pk):
    arch = get_object_or_404(BackupArchive, pk=pk)
    AuditEvent.objects.create(user=request.user, action='BACKUP_DOWNLOADED', model_name='BackupArchive', object_reference=str(arch.pk), details=f'{arch.size} bytes')
    name = f'elimusuite-backup-{(request.current_school.code or request.current_school.pk)}-{timezone.localtime(arch.created_at):%Y%m%d-%H%M}.zip'
    r = HttpResponse(bytes(arch.data), content_type='application/zip')
    r['Content-Disposition'] = f'attachment; filename="{name}"'
    r['Cache-Control'] = 'no-store'
    return r


# ---------------------------------------------------------------- scheduled jobs (free plan: called by GitHub Actions)
_running = threading.Lock()


def _run(task):
    from django.core.management import call_command
    try:
        call_command('daily_jobs', only=task)
    finally:
        close_old_connections()
        _running.release()


@csrf_exempt
@require_POST
def run_jobs(request):
    """POST /jobs/run/?task=morning|nightly with header 'Authorization: Bearer <JOBS_TOKEN>'. Disabled unless JOBS_TOKEN is set."""
    secret = os.environ.get('JOBS_TOKEN', '').strip()
    given = request.headers.get('Authorization', '').removeprefix('Bearer ').strip()
    if len(secret) < 24 or not hmac.compare_digest(secret, given):
        raise Http404
    task = request.GET.get('task', 'morning')
    if task not in ('morning', 'nightly', 'promotion'):
        return JsonResponse({'error': 'unknown task'}, status=400)
    if not _running.acquire(blocking=False):
        return JsonResponse({'status': 'already running'}, status=409)
    threading.Thread(target=_run, args=(task,), daemon=True).start()
    return JsonResponse({'status': 'started', 'task': task}, status=202)
