"""Scheduled fee reminders: on the last day of each month (or a chosen day) every parent of a learner with a fee balance gets an SMS
(and a portal notice). Run daily by `python manage.py daily_jobs` (Render cron) — it only sends on the scheduled day and once per month."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from school.models import Student, SchoolProfile, AuditEvent
from school.portal_services import send_sms
from school.tenant import set_current_school_id, reset_current_school_id
from .models import FeeReminderSettings, FeeReminderRun, ParentNotice, NoticeRecipient
from .services import fee_balance


def _paybill():
    try:
        from fintech.models import MpesaConfig
        c = MpesaConfig.objects.filter(active=True).first()
        return c.shortcode if c and c.shortcode_type == 'PAYBILL' else ''
    except Exception:
        return ''


def debtors(minimum=Decimal('1')):
    out = []
    for s in Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').prefetch_related('guardians').order_by('class_level__name', 'last_name'):
        bal = fee_balance(s)
        if bal >= max(minimum, Decimal('0.01')):
            out.append((s, bal))
    return out


class _Safe(dict):
    def __missing__(self, key):
        return '{' + key + '}'


def render(cfg, school, student, guardian, balance, paybill):
    line = f'Pay via M-Pesa Paybill {paybill}, account {student.admission_number}. ' if paybill else ''
    return cfg.template.format_map(_Safe(school=school.name, parent=(guardian.full_name.split() or ['Parent'])[0], learner=student.first_name, adm=student.admission_number,
                                         balance=f'{balance:,.0f}', paybill=paybill, paybill_line=line, **{'class': str(student.class_level)}))[:640]


@transaction.atomic
def send_for_current_school(school, user=None, trigger='MANUAL', period=None):
    cfg = FeeReminderSettings.for_school(school.pk)
    paybill = _paybill()
    rows = debtors(cfg.minimum_balance)
    period = period or timezone.localdate().strftime('%Y-%m')
    notice = None
    if cfg.also_portal and rows:
        notice = ParentNotice.objects.create(title=f'Fee balance reminder — {timezone.localdate():%B %Y}', include_info=False, include_fees=True, scope='SCHOOL',
                                             by_sms=True, by_portal=True, tag_staff=False, sent_by=user)
    sms, total = 0, Decimal('0')
    for s, bal in rows:
        total += bal
        for g in s.guardians.all():
            body = render(cfg, school, s, g, bal, paybill)
            r = NoticeRecipient.objects.create(notice=notice, guardian=g, student=s, phone=g.phone or '', body=body) if notice else None
            if g.phone:
                rec = send_sms(recipient=g.phone.strip(), message=body, user=user)
                sms += 1
                if r:
                    r.sms = rec
                    r.save(update_fields=['sms', 'updated_at'])
    if notice:
        notice.recipients_count, notice.sms_count = len(rows), sms
        notice.save(update_fields=['recipients_count', 'sms_count', 'updated_at'])
    run = FeeReminderRun.objects.create(period=period, trigger=trigger, learners=len(rows), sms_sent=sms, total_balance=total, notice=notice, run_by=user,
                                        note='' if rows else 'No learner had a balance above the minimum.')
    AuditEvent.objects.create(user=user, action='FEE_REMINDERS', model_name='FeeReminderRun', object_reference=period,
                              details=f'{trigger}: {len(rows)} learners, {sms} SMS, KES {total}')
    return run


def run_scheduled(today=None, force=False, stdout=None):
    """For every active school with reminders on: send if today is its scheduled day and it has not already sent this month."""
    today = today or timezone.localdate()
    period = today.strftime('%Y-%m')
    results = []
    for school in SchoolProfile.objects.filter(status='ACTIVE').order_by('pk'):
        token = set_current_school_id(school.pk)
        try:
            cfg = FeeReminderSettings.for_school(school.pk)
            if not cfg.enabled or not (force or cfg.due_on(today)):
                continue
            if FeeReminderRun.objects.filter(period=period, trigger='AUTO').exists():
                continue
            run = send_for_current_school(school, None, 'AUTO', period)
            results.append((school, run))
            if stdout:
                stdout.write(f'{school.name}: {run.learners} learners, {run.sms_sent} SMS')
        finally:
            reset_current_school_id(token)
    return results
