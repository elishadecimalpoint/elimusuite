"""Staff attendance, visitor log, school website and automations."""
import csv
from datetime import date, datetime

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required
from school.models import SchoolProfile, StaffMember
from school.simple_page import badge, link, page, post_button, style
from . import automation
from .forms import PostForm, RuleForm, SiteForm, VisitorForm
from .models import AutomationLog, AutomationRule, SchoolSite, SitePost, StaffAttendance, Visitor


def _csrf(request):
    from django.middleware.csrf import get_token
    return get_token(request)


def _parse_date(text, default=None):
    try:
        return datetime.strptime(text, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return default or timezone.localdate()


# ---------------------------------------------------------------- staff attendance
@permission_required('staffattendance.manage')
def staff_attendance(request):
    day = _parse_date(request.POST.get('date') or request.GET.get('date'))
    staff = list(StaffMember.objects.filter(active=True).order_by('full_name'))
    existing = {r.staff_id: r for r in StaffAttendance.objects.filter(date=day)}
    if request.method == 'POST':
        saved = 0
        for m in staff:
            status = request.POST.get(f'status_{m.pk}')
            if status not in dict(StaffAttendance.STATUS):
                continue
            note = (request.POST.get(f'note_{m.pk}') or '')[:160]
            tin = request.POST.get(f'in_{m.pk}') or None
            try:
                tin = datetime.strptime(tin, '%H:%M').time() if tin else None
            except ValueError:
                tin = None
            StaffAttendance.objects.update_or_create(staff=m, date=day, defaults={'status': status, 'note': note, 'time_in': tin, 'marked_by': request.user})
            saved += 1
        messages.success(request, f'Staff attendance saved for {day:%A %d %B %Y} ({saved} staff).')
        return redirect(f"{request.path}?date={day:%Y-%m-%d}")
    rows = []
    for m in staff:
        cur = existing.get(m.pk)
        opts = ''.join(format_html('<option value="{}" {}>{}</option>', k, 'selected' if (cur.status if cur else 'PRESENT') == k else '', v) for k, v in StaffAttendance.STATUS)
        rows.append([m.full_name, m.role or '—', mark_safe(f'<select class="form-select form-select-sm" name="status_{m.pk}">{opts}</select>'),
                     format_html('<input class="form-control form-control-sm" type="time" name="in_{}" value="{}">', m.pk, f'{cur.time_in:%H:%M}' if cur and cur.time_in else ''),
                     format_html('<input class="form-control form-control-sm" name="note_{}" value="{}" maxlength="160">', m.pk, cur.note if cur else '')])
    counts = {k: sum(1 for r in existing.values() if r.status == k) for k, _ in StaffAttendance.STATUS}
    head = format_html('<form method="get" class="d-flex gap-2 mb-3"><input type="date" class="form-control" style="max-width:200px" name="date" value="{}"><button class="btn btn-soft">Go</button> <a class="btn btn-soft" href="{}">Monthly report</a></form>',
                       f'{day:%Y-%m-%d}', reverse('staff_attendance_report'))
    table = ''.join(format_html('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>', *r) for r in rows)
    form = format_html('<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><input type="hidden" name="date" value="{}">'
                       '<div class="table-responsive"><table class="table align-middle"><thead><tr><th>Staff</th><th>Role</th><th>Status</th><th>Time in</th><th>Note</th></tr></thead><tbody>{}</tbody></table></div>'
                       '<button class="btn btn-primary">Save attendance</button></form>', _csrf(request), f'{day:%Y-%m-%d}', mark_safe(table))
    return page(request, kicker='People', title='Staff attendance', intro='Mark who is at work today. Staff you do not mark keep no record for the day.',
                kpis=[('Present', counts['PRESENT'], '#15803d'), ('Late', counts['LATE'], '#b45309'), ('Absent', counts['ABSENT'], '#dc2626'), ('On leave', counts['LEAVE']), ('Marked', len(existing))],
                extra_html=head, after_html=form)


@permission_required('staffattendance.manage')
def staff_attendance_report(request):
    today = timezone.localdate()
    try:
        y, m = (int(x) for x in (request.GET.get('month') or f'{today:%Y-%m}').split('-'))
        first = date(y, m, 1)
    except (ValueError, TypeError):
        first = today.replace(day=1)
    nxt = date(first.year + (first.month == 12), first.month % 12 + 1, 1)
    recs = StaffAttendance.objects.filter(date__gte=first, date__lt=nxt)
    by = {}
    for r in recs:
        by.setdefault(r.staff_id, {}).setdefault(r.status, 0)
        by[r.staff_id][r.status] += 1
    rows = []
    for s in StaffMember.objects.filter(active=True).order_by('full_name'):
        c = by.get(s.pk, {})
        marked = sum(c.values())
        att = c.get('PRESENT', 0) + c.get('LATE', 0) + c.get('OFFICIAL', 0)
        rows.append([s.full_name, c.get('PRESENT', 0), c.get('LATE', 0), c.get('ABSENT', 0), c.get('LEAVE', 0), marked, f'{att * 100 / marked:.0f}%' if marked else '—'])
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="staff-attendance-{first:%Y-%m}.csv"'
        w = csv.writer(resp)
        w.writerow(['Staff', 'Present', 'Late', 'Absent', 'On leave', 'Days marked', 'Attendance %'])
        w.writerows(rows)
        return resp
    head = format_html('<form method="get" class="d-flex gap-2 mb-3"><input type="month" class="form-control" style="max-width:200px" name="month" value="{}"><button class="btn btn-soft">Show</button> <a class="btn btn-soft" href="?month={}&export=csv">Export CSV</a></form>',
                       f'{first:%Y-%m}', f'{first:%Y-%m}')
    return page(request, kicker='People', title=f'Staff attendance: {first:%B %Y}', extra_html=head, actions=[(reverse('staff_attendance'), 'Daily register')],
                table={'headers': ['Staff', 'Present', 'Late', 'Absent', 'On leave', 'Days marked', 'Attendance'], 'rows': rows, 'numeric': {1, 2, 3, 4, 5, 6}, 'empty': 'No staff.'})


# ---------------------------------------------------------------- visitors
@permission_required('visitors.manage')
def visitors_home(request):
    day = _parse_date(request.GET.get('date'))
    form = style(VisitorForm(request.POST or None))
    if request.method == 'POST' and form.is_valid():
        v = form.save(commit=False)
        v.signed_in_by = request.user
        v.save()
        messages.success(request, f'{v.name} signed in.')
        return redirect('visitors_home')
    if request.GET.get('export') == 'csv':
        resp = HttpResponse(content_type='text/csv')
        resp['Content-Disposition'] = f'attachment; filename="visitors-{day:%Y-%m-%d}.csv"'
        w = csv.writer(resp)
        w.writerow(['Name', 'ID', 'Phone', 'Organisation', 'Purpose', 'Visiting', 'Vehicle', 'Badge', 'In', 'Out'])
        for v in Visitor.objects.filter(time_in__date=day):
            w.writerow([v.name, v.id_number, v.phone, v.organisation, v.purpose, v.person_visited, v.vehicle, v.badge_number, f'{timezone.localtime(v.time_in):%H:%M}', f'{timezone.localtime(v.time_out):%H:%M}' if v.time_out else ''])
        return resp
    csrf = _csrf(request)
    items = list(Visitor.objects.filter(time_in__date=day))
    rows = [[v.name, v.purpose, v.person_visited or '—', v.phone or '—', v.badge_number or '—', f'{timezone.localtime(v.time_in):%H:%M}',
             f'{timezone.localtime(v.time_out):%H:%M}' if v.time_out else post_button(reverse('visitor_out', args=[v.pk]), 'Sign out', csrf, 'btn btn-sm btn-primary')] for v in items]
    inside = sum(1 for v in items if not v.time_out)
    head = format_html('<form method="get" class="d-flex gap-2 mb-3"><input type="date" class="form-control" style="max-width:200px" name="date" value="{}"><button class="btn btn-soft">Go</button> <a class="btn btn-soft" href="?date={}&export=csv">Export CSV</a></form>', f'{day:%Y-%m-%d}', f'{day:%Y-%m-%d}')
    return page(request, kicker='Gate', title='Visitors', intro='Sign visitors in at the gate and out when they leave.', kpis=[('Visitors today' if day == timezone.localdate() else 'Visitors', len(items)), ('Still inside', inside, '#b45309')],
                extra_html=head, table={'headers': ['Visitor', 'Purpose', 'Visiting', 'Phone', 'Badge', 'In', 'Out'], 'rows': rows, 'empty': 'No visitors on this day.'}, form=form, form_title='Sign a visitor in', form_submit='Sign in')


@permission_required('visitors.manage')
def visitor_out(request, pk):
    v = get_object_or_404(Visitor, pk=pk)
    if request.method == 'POST' and not v.time_out:
        v.time_out = timezone.now()
        v.save(update_fields=['time_out', 'updated_at'])
        messages.success(request, f'{v.name} signed out.')
    return redirect('visitors_home')


# ---------------------------------------------------------------- school website
SITE_NAV = [('site_settings', 'Website'), ('site_news', 'News')]


@permission_required('website.manage')
def site_settings(request):
    site = SchoolSite.objects.first()
    form = style(SiteForm(request.POST or None, request.FILES or None, instance=site))
    if request.method == 'POST' and form.is_valid():
        s = form.save(commit=False)
        s.save()
        messages.success(request, 'Website saved.')
        return redirect('site_settings')
    school = request.current_school
    url = request.build_absolute_uri(reverse('public_site', args=[school.code or school.pk]))
    live = bool(site and site.published)
    note = format_html('Your public page: <a href="{}" target="_blank">{}</a> {}', url, url, badge('live', 'ok') if live else badge('hidden: tick "Show the website to the public" and save', 'warn'))
    return page(request, kicker='School', title='School website', intro=note, nav=SITE_NAV, active='site_settings', form=form, form_title='Website content', form_submit='Save website', multipart=True,
                actions=[(url, 'Open public page', 'btn btn-soft btn-sm', True)])


@permission_required('website.manage')
def site_news(request):
    form = style(PostForm(request.POST or None))
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'News item added.')
        return redirect('site_news')
    csrf = _csrf(request)
    rows = [[p.title, f'{p.date:%d %b %Y}', badge('Published' if p.published else 'Hidden', 'ok' if p.published else 'muted'), post_button(reverse('site_post_delete', args=[p.pk]), 'Delete', csrf, 'btn btn-sm btn-outline-danger', confirm='Delete this news item?')] for p in SitePost.objects.all()]
    return page(request, kicker='School', title='Website news', nav=SITE_NAV, active='site_news', table={'headers': ['Title', 'Date', 'Status', ''], 'rows': rows, 'empty': 'No news yet.'}, form=form, form_title='Add news', form_submit='Publish')


@permission_required('website.manage')
def site_post_delete(request, pk):
    if request.method == 'POST':
        get_object_or_404(SitePost, pk=pk).delete()
        messages.success(request, 'News item deleted.')
    return redirect('site_news')


def public_site(request, code):
    """The school's public page. Needs no sign-in; shows nothing unless the school ticked "Show the website"."""
    school = SchoolProfile.objects.filter(code__iexact=str(code)).first() or (SchoolProfile.objects.filter(pk=int(code)).first() if str(code).isdigit() else None)
    site = SchoolSite.all_objects.filter(school=school, published=True).first() if school else None
    if not school or not site or school.status != 'ACTIVE':
        raise Http404
    posts = list(SitePost.all_objects.filter(school=school, published=True)[:6]) if site.show_news else []
    apply_url = reverse('public_apply', args=[school.pk]) if site.show_apply_button else ''
    return render(request, 'schoolplus/public_site.html', {'school': school, 'site': site, 'posts': posts, 'apply_url': apply_url})


# ---------------------------------------------------------------- automations
@permission_required('automations.manage')
def automations_home(request):
    form = style(RuleForm(request.POST or None))
    if request.method == 'POST' and request.POST.get('action') == 'run_all':
        n = automation.run_all(request.current_school)
        messages.success(request, f'Automations ran: {n} message(s) sent.')
        return redirect('automations_home')
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Automation created. It runs every morning, or press "Run all now".')
        return redirect('automations_home')
    csrf = _csrf(request)
    rules = list(AutomationRule.objects.all())
    rows = [[r.name, r.get_trigger_display().replace('N', str(r.threshold)) if r.trigger != 'BIRTHDAY' else r.get_trigger_display(), r.message, f'{r.last_run:%d %b %H:%M}' if r.last_run else 'Never',
             badge('On' if r.active else 'Off', 'ok' if r.active else 'muted'),
             format_html('{} {} {}', post_button(reverse('automation_toggle', args=[r.pk]), 'Turn off' if r.active else 'Turn on', csrf), post_button(reverse('automation_run', args=[r.pk]), 'Run now', csrf),
                         post_button(reverse('automation_delete', args=[r.pk]), 'Delete', csrf, 'btn btn-sm btn-outline-danger', confirm='Delete this automation?'))] for r in rules]
    log = [[f'{g.created_at:%d %b %H:%M}', g.rule.name, g.student.full_name, g.phone, g.message[:90], badge('sent' if g.ok else 'failed', 'ok' if g.ok else 'bad')] for g in AutomationLog.objects.select_related('rule', 'student')[:30]]
    runall = format_html('<form method="post" class="mb-3"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><input type="hidden" name="action" value="run_all"><button class="btn btn-primary">Run all automations now</button></form>', csrf)
    return page(request, kicker='School', title='Automations', intro='Messages that send themselves to a learner\'s guardian when something happens. Without an SMS provider set up, messages are only recorded as simulated.',
                extra_html=runall, tables=[{'title': 'Your automations', 'headers': ['Name', 'When', 'Message', 'Last run', 'Status', ''], 'rows': rows, 'empty': 'No automations yet. Add one on the right.'},
                                           {'title': 'Recent messages', 'headers': ['When', 'Automation', 'Learner', 'Phone', 'Message', ''], 'rows': log, 'empty': 'Nothing sent yet.'}],
                form=form, form_title='New automation', form_submit='Create automation')


def _rule_action(request, pk, fn):
    rule = get_object_or_404(AutomationRule, pk=pk)
    if request.method == 'POST':
        fn(rule)
    return redirect('automations_home')


@permission_required('automations.manage')
def automation_toggle(request, pk):
    def go(r):
        r.active = not r.active
        r.save(update_fields=['active', 'updated_at'])
    return _rule_action(request, pk, go)


@permission_required('automations.manage')
def automation_delete(request, pk):
    return _rule_action(request, pk, lambda r: r.delete())


@permission_required('automations.manage')
def automation_run(request, pk):
    def go(r):
        sent, skipped = automation.run_rule(r, school_name=request.current_school.name)
        messages.success(request, f'{r.name}: {sent} message(s) sent, {skipped} skipped (no phone number or already messaged).')
    return _rule_action(request, pk, go)
