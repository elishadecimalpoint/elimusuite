"""The "Ask" box: answers common questions about the school from its own records, in plain words. No outside service is used, so
nothing leaves the system, and a person only gets answers about things their role may see."""
import re
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from school.funds import balances
from school.access_control import request_has_permission
from school.models import AttendanceRecord, ClassLevel, Payment, StaffMember, Student


def _kes(v):
    return f'KES {Decimal(v or 0):,.0f}'


def _find_class(q):
    best = None
    for c in ClassLevel.objects.all():
        n = c.name.lower()
        if n in q and (best is None or len(n) > len(best.name)):
            best = c
    return best


def _balance_map():
    ids = list(Student.objects.filter(status='ACTIVE').values_list('pk', flat=True))
    return {pk: a['fees']['balance'] for pk, a in balances(ids).items()}


def _learner_hits(q):
    words = [w for w in re.findall(r"[a-z']{2,}", q) if w not in STOP]
    if not words:
        return []
    cond = Q()
    for w in words:
        cond &= Q(first_name__icontains=w) | Q(last_name__icontains=w) | Q(middle_name__icontains=w) | Q(admission_number__icontains=w)
    return list(Student.objects.filter(cond).select_related('class_level')[:8])


STOP = {'the', 'of', 'for', 'is', 'what', 'whats', 'how', 'much', 'does', 'owe', 'owes', 'balance', 'fee', 'fees', 'find', 'search', 'who', 'learner', 'student', 'show', 'me', 'a', 'an', 'to', 'in',
        'and', 'my', 'about', 'tell', 'please', 'pay', 'paid', 'his', 'her', 'has', 'have', 'many', 'are', 'there', 'at', 'total', 'class', 'today', 'this', 'term', 'balances'}


def answer(request, question):
    """Returns {'title', 'lines': [..], 'rows': [[..]], 'headers': [..], 'link': (url, text)} or a polite fallback."""
    q = ' '.join(question.lower().replace('?', ' ').split())
    today = timezone.localdate()
    can_fin = request_has_permission(request, 'finance.view')
    can_stu = request_has_permission(request, 'students.view')

    def need(ok, what):
        return None if ok else {'title': 'Not available to your role', 'lines': [f'Your role cannot see {what}. Ask an administrator if you need access.']}

    if not q:
        return {'title': 'Ask about your school', 'lines': SUGGESTIONS}
    if re.search(r'registers?.*(not|yet|missing|pending)|(not|who).*(taken|marked).*register|which (streams|classes).*(not|yet)', q):
        from .kpis import registers_missing
        miss = registers_missing(today, timezone.localtime().replace(hour=23))
        return {'title': 'Registers not taken today', 'lines': [f'{len(miss)} stream(s) have not taken today\'s register.' if miss else 'Every stream has taken today\'s register (or it is a weekend).'] + miss,
                'link': (reverse('attendance_register'), 'Open the register')}
    if re.search(r'birthday', q):
        got = Student.objects.filter(status='ACTIVE', date_of_birth__month=today.month, date_of_birth__day=today.day).select_related('class_level')
        r = need(can_stu, 'learner records')
        return r or {'title': 'Birthdays today', 'lines': [f'{got.count()} learner(s) celebrate a birthday today.'], 'headers': ['Learner', 'Class'], 'rows': [[s.full_name, str(s.class_level or '')] for s in got[:30]]}
    if re.search(r'attendance|present|absent', q):
        a = AttendanceRecord.objects.filter(date=today).aggregate(n=Count('id'), p=Count('id', filter=Q(status__in=('PRESENT', 'LATE'))), a=Count('id', filter=Q(status='ABSENT')))
        if not a['n']:
            return {'title': 'Attendance today', 'lines': ['No register has been taken yet today.'], 'link': (reverse('attendance_register'), 'Take the register')}
        return {'title': 'Attendance today', 'lines': [f'{a["p"]} present, {a["a"]} absent out of {a["n"]} marked ({a["p"] * 100 / a["n"]:.0f}% attendance).'], 'link': (reverse('attendance_report'), 'Attendance report')}
    if re.search(r'(fees?|money|payments?).*(collected|received|paid)|collected|collection', q) and not re.search(r'balance of|owe', q):
        r = need(can_fin, 'fee payments')
        if r:
            return r
        start = today.replace(day=1) if 'month' in q else (today if 'today' in q else None)
        pay = Payment.objects.filter(status='ACTIVE')
        label = 'in total'
        if start:
            pay = pay.filter(payment_date__gte=start)
            label = 'today' if 'today' in q else 'this month'
        return {'title': 'Fees collected', 'lines': [f'{_kes(pay.aggregate(t=Sum("amount"))["t"])} collected {label} ({pay.count()} payments).'], 'link': (reverse('finance_dashboard'), 'Open finance')}
    if re.search(r'defaulter|owe(s)? the most|highest balance|top.*(owing|balances)|outstanding|arrears|who owes', q) and not _learner_hits_named(q):
        r = need(can_fin, 'fee balances')
        if r:
            return r
        bal = sorted(((b, pk) for pk, b in _balance_map().items() if b > 0), reverse=True)
        names = {s.pk: s for s in Student.objects.filter(pk__in=[pk for _, pk in bal[:10]]).select_related('class_level')}
        return {'title': 'Largest fee balances', 'lines': [f'{len(bal)} learner(s) owe a total of {_kes(sum(b for b, _ in bal))}.'], 'headers': ['Learner', 'Class', 'Balance'],
                'rows': [[names[pk].full_name, str(names[pk].class_level or ''), _kes(b)] for b, pk in bal[:10]], 'link': (reverse('overdue_fees'), 'Overdue fees and plans')}
    if re.search(r'how many (learners|students|pupils)|number of (learners|students|pupils)|total (learners|students|enrol)', q):
        r = need(can_stu, 'learner records')
        if r:
            return r
        c = _find_class(q)
        qs = Student.objects.filter(status='ACTIVE')
        if c:
            qs = qs.filter(class_level=c)
        by = {k or 'Other': v for k, v in qs.filter(gender__in=['F', 'M']).values_list('gender').annotate(n=Count('id'))}
        return {'title': f'Learners{" in " + c.name if c else ""}', 'lines': [f'{qs.count()} active learners{" in " + c.name if c else ""} ({by.get("F", 0)} girls, {by.get("M", 0)} boys).'], 'link': (reverse('student_list'), 'Learner directory')}
    if re.search(r'how many (staff|teachers)|number of (staff|teachers)', q):
        n = StaffMember.objects.filter(active=True).count()
        return {'title': 'Staff', 'lines': [f'{n} active staff members.']}
    hits = _learner_hits(q)
    if hits:
        if not can_stu:
            return need(False, 'learner records')
        show_bal = can_fin and re.search(r'balance|owe|fee|pay|paid', q)
        bal = _balance_map() if show_bal else {}
        rows = [[{'t': s.full_name, 'u': reverse('student_detail', args=[s.pk])}, s.admission_number, str(s.class_level or '')] + ([_kes(bal.get(s.pk, 0))] if show_bal else []) for s in hits]
        return {'title': f'{len(hits)} learner(s) found', 'lines': [], 'headers': ['Learner', 'Adm. no.', 'Class'] + (['Fee balance'] if show_bal else []), 'rows': rows}
    return {'title': 'I did not understand that', 'lines': ['Try one of these:'] + SUGGESTIONS}


def _learner_hits_named(q):
    return bool(re.search(r'\b(of|for)\s+[a-z]{3,}\s+[a-z]{3,}', q))


SUGGESTIONS = ['How many learners are in Grade 4?', 'Attendance today', 'Which registers have not been taken?', 'Fees collected this month', 'Who owes the most fees?',
               'Balance of Brian Kiprotich', 'Birthdays today', 'How many teachers do we have?']
