from django.middleware.csrf import get_token
from django.urls import reverse
from django.utils.html import escape, format_html
from django.contrib import messages
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from school.access_control import permission_required
from school.cbc import sort_key
from school.models import Student, Stream, ClassLevel, Examination, Guardian, StaffMember, AuditEvent
from school.portal_services import send_sms
from .models import ParentNotice, NoticeRecipient, NoticeTag
from . import services
from django.utils.safestring import mark_safe


def _paybill():
    try:
        from fintech.models import MpesaConfig
        c = MpesaConfig.objects.filter(active=True).first()
        return c.shortcode if c and c.shortcode_type == 'PAYBILL' else ''
    except Exception:
        return ''


def _notice_from_post(request):
    p = request.POST
    n = ParentNotice(title=(p.get('title') or '').strip()[:140], include_info=bool(p.get('include_info')), info_text=(p.get('info_text') or '').strip(),
                     include_results=bool(p.get('include_results')), include_fees=bool(p.get('include_fees')),
                     fees_note=(p.get('fees_note') or '').strip()[:200], scope=p.get('scope') if p.get('scope') in dict(ParentNotice.SCOPE) else 'STREAM',
                     venue=(p.get('venue') or '').strip()[:120], by_sms=bool(p.get('by_sms')), by_portal=bool(p.get('by_portal')),
                     by_email=bool(p.get('by_email')), tag_staff=bool(p.get('tag_staff')), sent_by=request.user)
    dt = parse_datetime(p.get('event_date') or '')
    n.event_date = timezone.make_aware(dt) if dt and timezone.is_naive(dt) else dt
    n.exam = Examination.objects.filter(pk=p.get('exam') or 0).first()
    n.stream = Stream.objects.filter(pk=p.get('stream') or 0).first() if n.scope == 'STREAM' else None
    n.class_level = ClassLevel.objects.filter(pk=p.get('class_level') or 0).first() if n.scope == 'CLASS' else None
    if n.scope == 'CLUB':
        from welfare.models import Club
        n.club = Club.objects.filter(pk=p.get('club') or 0).first()
    if n.scope == 'HOSTEL':
        from boarding.models import Hostel
        n.hostel = Hostel.objects.filter(pk=p.get('hostel') or 0).first()
    if n.scope == 'STUDENT':
        q = (p.get('student_q') or '').strip()
        n.student = Student.objects.filter(Q(admission_number__iexact=q) | Q(pk=int(q) if q.isdigit() else 0)).first() if q else None
    return n


def _errors(n, students):
    errs = []
    if not n.title:
        errs.append('Give the message a title (e.g. "Academic day", "Mid-term results", "Fee reminder").')
    if not (n.include_info or n.include_results or n.include_fees):
        errs.append('Choose what to send: information, results, fee balance — one, any two or all three.')
    if n.include_info and not n.info_text:
        errs.append('Write the information to send.')
    if n.include_results and not n.exam:
        errs.append('Choose the exam whose results to send.')
    if not (n.by_sms or n.by_portal or n.by_email):
        errs.append('Choose at least one way to send it.')
    if not students:
        errs.append('No learners match who you chose.')
    return errs


@permission_required('parents.message')
def compose(request):
    levels = sorted(ClassLevel.objects.all(), key=lambda c: sort_key(c.name))
    ctx = {'levels': levels, 'streams': Stream.objects.select_related('class_level').order_by('class_level__name', 'name'),
           'exams': Examination.objects.select_related('class_level').order_by('-date', '-pk')[:150], 'paybill': _paybill(), 'post': request.POST,
           'clubs': __import__('welfare.models', fromlist=['Club']).Club.objects.filter(active=True).order_by('name'),
           'hostels': __import__('boarding.models', fromlist=['Hostel']).Hostel.objects.filter(active=True).order_by('name')}
    if request.method == 'POST':
        n = _notice_from_post(request)
        students = list(services.students_for(n))
        errs = _errors(n, students)
        if errs:
            for e in errs:
                messages.error(request, e)
            return render(request, 'parentcomms/compose.html', ctx)
        analysis = None
        if n.include_results:
            from analytics.engine import compute_exam
            analysis = compute_exam(n.exam)
            analysis['exam'] = n.exam
        school = request.current_school
        msgs = list(services.compose(n, school, students, analysis, ctx['paybill']))
        tags = services.staff_to_tag(n, school, students) if (n.tag_staff and n.include_info) else []
        no_phone = sum(1 for s in students if not any(g.phone for g in s.guardians.all()))
        if request.POST.get('action') != 'send':
            ctx.update(preview=msgs[:5], total=len(msgs), learners=len(students), tags=tags, no_phone=no_phone, notice=n,
                       sms_parts=max((len(b) - 1) // 153 + 1 for _, _, b in msgs) if msgs else 0)
            return render(request, 'parentcomms/compose.html', ctx)
        with transaction.atomic():
            n.save()
            sent = 0
            for g, s, body in msgs:
                r = NoticeRecipient.objects.create(notice=n, guardian=g, student=s, phone=g.phone or '', body=body)
                if n.by_sms and g.phone:
                    r.sms = send_sms(recipient=g.phone.strip(), message=body, user=request.user)
                    sent += 1
                if n.by_email and g.email:
                    try:
                        send_mail(f'{school.name}: {n.title}', body, None, [g.email], fail_silently=True)
                        r.emailed = True
                    except Exception:
                        pass
                r.save()
            for t in tags:
                tag = NoticeTag.objects.create(notice=n, user=t['user'], staff=t['staff'], name=t['name'], reason=t['reason'][:160])
                if n.by_sms and t['phone']:
                    tag.sms = send_sms(recipient=t['phone'], message=f'{school.name}: you are tagged on "{n.title}" sent to parents of {n.audience}. '
                                                                     f'{services.info_line(n)}'[:640], user=request.user)
                    tag.save(update_fields=['sms', 'updated_at'])
            n.recipients_count, n.sms_count = len(msgs), sent
            n.save(update_fields=['recipients_count', 'sms_count', 'updated_at'])
            AuditEvent.objects.create(user=request.user, action='SEND', model_name='ParentNotice', object_reference=str(n.pk),
                                      details=f'{n.title}: {len(msgs)} parents, {len(tags)} staff tagged')
        messages.success(request, f'Sent to {len(msgs)} parent(s)' + (f'; {len(tags)} staff tagged' if tags else '') + '.')
        return redirect('parent_notice_detail', pk=n.pk)
    return render(request, 'parentcomms/compose.html', ctx)


@permission_required('parents.message')
def notice_list(request):
    notices = ParentNotice.objects.select_related('sent_by', 'stream', 'class_level', 'student', 'exam').annotate(ntags=Count('tags'))
    return render(request, 'parentcomms/list.html', {'notices': notices[:200]})


@permission_required('parents.message')
def notice_detail(request, pk):
    n = get_object_or_404(ParentNotice, pk=pk)
    recips = n.recipients.select_related('guardian', 'student', 'sms')
    stats = {'sent': recips.filter(sms__status='SENT').count(), 'simulated': recips.filter(sms__status='SIMULATED').count(),
             'failed': recips.filter(sms__status='FAILED').count(), 'read': recips.filter(read_at__isnull=False).count()}
    return render(request, 'parentcomms/detail.html', {'n': n, 'recipients': recips, 'tags': n.tags.select_related('user'), 'stats': stats})


def inbox(request):
    """Parents: messages from school. Staff: notices they are tagged on."""
    if not request.user.is_authenticated:
        return redirect('login')
    g = Guardian.objects.filter(user=request.user).first()
    if request.method == 'POST' and request.POST.get('ack'):
        NoticeTag.objects.filter(pk=request.POST['ack'], user=request.user).update(acknowledged_at=timezone.now())
        return redirect('notice_inbox')
    items = []
    if g:
        items = list(NoticeRecipient.objects.filter(guardian=g, notice__by_portal=True).select_related('notice', 'student').order_by('-created_at')[:100])
        NoticeRecipient.objects.filter(pk__in=[i.pk for i in items], read_at__isnull=True).update(read_at=timezone.now())
    tags = NoticeTag.objects.filter(user=request.user).select_related('notice', 'notice__sent_by')[:100]
    return render(request, 'parentcomms/inbox.html', {'items': items, 'tags': tags, 'guardian': g})


# ------------------------------------------------------------------ automatic fee reminders
from django import forms as _forms  # noqa: E402
from school.simple_page import page as _page, style as _style, money as _money, badge as _badge  # noqa: E402
from .models import FeeReminderSettings, FeeReminderRun  # noqa: E402
from . import reminders as _rem  # noqa: E402


class FeeReminderForm(_forms.ModelForm):
    class Meta:
        model = FeeReminderSettings
        fields = ['enabled', 'schedule', 'day_of_month', 'minimum_balance', 'template', 'also_portal']
        widgets = {'template': _forms.Textarea(attrs={'rows': 5})}

    def clean_day_of_month(self):
        d = self.cleaned_data['day_of_month']
        if not 1 <= d <= 28:
            raise _forms.ValidationError('Pick a day from 1 to 28 (use "Last day" for month end).')
        return d


@permission_required('feereminders.manage')
def fee_reminders(request):
    school = request.current_school
    cfg = FeeReminderSettings.for_school(school.pk)
    form = _style(FeeReminderForm(request.POST if request.POST.get('save') else None, instance=cfg))
    if request.method == 'POST':
        if request.POST.get('save') and form.is_valid():
            form.save()
            messages.success(request, 'Fee reminder settings saved.')
            return redirect('fee_reminders')
        if request.POST.get('send_now'):
            run = _rem.send_for_current_school(school, request.user, 'MANUAL')
            messages.success(request, f'Reminders sent to parents of {run.learners} learner(s): {run.sms_sent} SMS, KES {run.total_balance:,.0f} outstanding.')
            return redirect('fee_reminders')
    rows_preview = _rem.debtors(cfg.minimum_balance)
    import calendar as _cal
    today = timezone.localdate()
    nxt = today.replace(day=_cal.monthrange(today.year, today.month)[1]) if cfg.schedule == 'LAST_DAY' else today.replace(day=min(cfg.day_of_month, 28))
    if nxt < today or (nxt == today and FeeReminderRun.objects.filter(period=today.strftime('%Y-%m'), trigger='AUTO').exists()):
        y, m = (today.year + (today.month == 12), today.month % 12 + 1)
        nxt = today.replace(year=y, month=m, day=_cal.monthrange(y, m)[1] if cfg.schedule == 'LAST_DAY' else min(cfg.day_of_month, 28))
    sample = ''
    if rows_preview:
        s, bal = rows_preview[0]
        g = s.guardians.first()
        if g:
            sample = _rem.render(cfg, school, s, g, bal, _rem._paybill())
    runs = FeeReminderRun.objects.select_related('run_by', 'notice')[:24]
    csrf = get_token(request)
    side = (f'<form method="post" class="es-card es-card-body mb-3" onsubmit="return confirm(\'Send fee reminders to all parents with a balance now?\')">'
            f'<input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="send_now" value="1"><h2 class="h6">Send now</h2>'
            f'<p class="small muted mb-2">{len(rows_preview)} learner(s) currently owe at least KES {cfg.minimum_balance:,.0f}.</p><button class="btn btn-soft btn-sm">Send reminders now</button></form>')
    if sample:
        side += f'<div class="es-card es-card-body"><h2 class="h6">Sample message</h2><p class="small mb-0" style="white-space:pre-wrap">{escape(sample)}</p></div>'
    status = (f'<b>On</b> — next automatic send: <b>{nxt:%A %d %B %Y}</b> to parents of learners owing at least KES {cfg.minimum_balance:,.0f}.' if cfg.enabled
              else '<b>Off</b> — reminders only go out when you press "Send now".')
    return _page(request, kicker='Parents', title='Automatic fee reminders', intro=mark_safe(status + ' The server sends them once that day (cron job <code>python manage.py daily_jobs</code>).'),
                 kpis=[('Learners with a balance', len(rows_preview)), ('Total outstanding (KES)', f'{sum((b for _, b in rows_preview), 0):,.0f}'),
                       ('Runs so far', FeeReminderRun.objects.count())],
                 nav=[('parent_notice_list', 'Messages to parents'), ('fee_reminders', 'Automatic fee reminders')], active='fee_reminders',
                 table={'title': 'Reminder runs', 'headers': ['Date', 'Period', 'Trigger', 'Learners', 'SMS', 'Outstanding', 'By', ''],
                        'rows': [[timezone.localtime(r.created_at).strftime('%d %b %Y %H:%M'), r.period, _badge(r.get_trigger_display(), 'info' if r.trigger == 'AUTO' else 'muted'),
                                  r.learners, r.sms_sent, _money(r.total_balance), (r.run_by.get_full_name() or r.run_by.username) if r.run_by else 'System',
                                  format_html('<a class="btn btn-soft btn-sm" href="{}">Messages</a>', reverse('parent_notice_detail', args=[r.notice_id])) if r.notice_id else (r.note or '')]
                                 for r in runs], 'numeric': {3, 4, 5}, 'empty': 'No reminders sent yet.'},
                 form=form, form_title='Settings', form_submit='Save settings', form_hidden={'save': '1'}, side_html=side)
