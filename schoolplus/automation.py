"""Automations: simple "when this happens, send this SMS" rules, run once a day or on demand."""
import calendar
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from school.funds import balances
from school.models import AttendanceRecord, Student
from school.portal_services import send_sms
from .models import AutomationLog, AutomationRule


def _phone(student):
    g = student.guardians.exclude(phone='').first()
    return g.phone if g else ''


def _balances():
    ids = list(Student.objects.filter(status='ACTIVE').values_list('pk', flat=True))
    return {pk: a['fees']['balance'] for pk, a in balances(ids).items()}


def candidates(rule, today=None):
    """[(student, {tags})] for the learners this rule applies to right now."""
    today = today or timezone.localdate()
    out = []
    if rule.trigger == 'BIRTHDAY':
        for s in Student.objects.filter(status='ACTIVE', date_of_birth__month=today.month, date_of_birth__day=today.day).select_related('class_level'):
            out.append((s, {}))
    elif rule.trigger == 'FEE_BALANCE':
        bal = _balances()
        for s in Student.objects.filter(status='ACTIVE', pk__in=[pk for pk, b in bal.items() if b > rule.threshold]).select_related('class_level'):
            out.append((s, {'balance': f'KES {bal[s.pk]:,.0f}'}))
    elif rule.trigger == 'ABSENT_DAYS':
        days = list(AttendanceRecord.objects.filter(date__lte=today).order_by('-date').values_list('date', flat=True).distinct()[:max(rule.threshold, 1)])
        if len(days) >= rule.threshold and days:
            absent = {}
            for sid, d in AttendanceRecord.objects.filter(date__in=days, status='ABSENT').values_list('student_id', 'date'):
                absent.setdefault(sid, set()).add(d)
            ids = [sid for sid, ds in absent.items() if len(ds) >= len(days)]
            for s in Student.objects.filter(status='ACTIVE', pk__in=ids).select_related('class_level'):
                out.append((s, {'days': str(rule.threshold)}))
    return out


def run_rule(rule, today=None, school_name=''):
    """Send the SMS for every learner the rule applies to (skipping anyone messaged within the repeat window). Returns (sent, skipped)."""
    today = today or timezone.localdate()
    since = timezone.now() - timedelta(days=max(rule.repeat_after_days, 1) if rule.trigger != 'BIRTHDAY' else 300)
    sent = skipped = 0
    for student, tags in candidates(rule, today):
        phone = _phone(student)
        if not phone or AutomationLog.objects.filter(rule=rule, student=student, created_at__gte=since).exists():
            skipped += 1
            continue
        text = rule.message
        for k, v in {'learner': student.first_name, 'class': student.class_level.name if student.class_level else '', 'school': school_name, **tags}.items():
            text = text.replace('{' + k + '}', str(v))
        rec = send_sms(recipient=phone, message=text[:400])
        AutomationLog.objects.create(rule=rule, student=student, phone=phone, message=text[:400], ok=rec.status != 'FAILED')
        sent += 1
    rule.last_run = timezone.now()
    rule.save(update_fields=['last_run', 'updated_at'])
    return sent, skipped


def run_all(school, today=None):
    total = 0
    for rule in AutomationRule.objects.filter(active=True):
        total += run_rule(rule, today, school.name)[0]
    return total


def run_all_schools(today=None):
    """Morning job: run every active automation of every active school. One school failing never stops the others."""
    import logging
    from school.models import SchoolProfile
    from school.tenant import reset_current_school_id, set_current_school_id
    total = 0
    for school in SchoolProfile.objects.filter(status='ACTIVE'):
        token = set_current_school_id(school.pk)
        try:
            total += run_all(school, today)
        except Exception:
            logging.getLogger(__name__).exception('automations failed for school %s', school.pk)
        finally:
            reset_current_school_id(token)
    return total
