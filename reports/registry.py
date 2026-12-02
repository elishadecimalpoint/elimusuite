"""Report definitions. Each report declares its filters and returns columns, rows and optional totals.

Adding a report = writing one function decorated with @report(...). The views, filters, on-screen table
and CSV / Excel / PDF exports are generic.
"""
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum, Count, Q, Avg, Max, Min
from django.utils import timezone

from school.models import (
    Student, Guardian, ClassLevel, Stream, Term, AcademicYear, Examination, Mark, Subject, GradeBand, AttendanceRecord,
    FeeCharge, Payment, PaymentAllocation, Expense, PaymentVoucher, LedgerAccount, JournalLine, StaffMember,
    Book, BookCopy, Loan, TransportRoute, TransportInvoice, StudentTransportAssignment, TransportFare, FeeStructure,
)

ZERO = Decimal('0.00')
REPORTS = OrderedDict()
CATEGORIES = ['Learners', 'Attendance', 'Academics', 'Fees & receivables', 'Accounts', 'Transport', 'Library', 'Clubs & welfare', 'Staff', 'Admissions']


class Report:
    def __init__(self, key, title, category, permission, filters, description, func, landscape=False):
        self.key, self.title, self.category, self.permission = key, title, category, permission
        self.filters, self.description, self.func, self.landscape = filters, description, func, landscape


def report(key, title, category, permission, filters=(), description='', landscape=False):
    def deco(func):
        REPORTS[key] = Report(key, title, category, permission, list(filters), description, func, landscape)
        return func
    return deco


def result(columns, rows, totals=None, notes='', subtitle=''):
    return {'columns': columns, 'rows': rows, 'totals': totals, 'notes': notes, 'subtitle': subtitle}


def _d(v):
    return v if v is not None else ZERO


def _pct(part, whole):
    return round(float(part) / float(whole) * 100, 1) if whole else 0.0


def _grade(pct):
    band = GradeBand.objects.filter(minimum__lte=pct, maximum__gte=pct).first() if pct is not None else None
    return band.name if band else ''


def _students(p):
    qs = Student.objects.select_related('class_level', 'stream')
    if p.get('class_level'):
        qs = qs.filter(class_level=p['class_level'])
    if p.get('stream'):
        qs = qs.filter(stream=p['stream'])
    return qs


# ============================================================ LEARNERS
@report('class_list', 'Class list', 'Learners', 'students.view', ['class_level', 'stream', 'status'], 'Learners in a class or stream with admission details.')
def class_list(p):
    qs = _students(p).filter(status=p.get('status') or 'ACTIVE').order_by('class_level__name', 'stream__name', 'last_name', 'first_name')
    rows = [[i, s.admission_number, s.full_name, s.get_gender_display(), s.class_level.name, s.stream.name if s.stream else '',
             s.date_of_birth, s.admission_date] for i, s in enumerate(qs, 1)]
    return result(['#', 'Adm. no.', 'Name', 'Gender', 'Class', 'Stream', 'Date of birth', 'Admitted'], rows)


@report('enrolment_summary', 'Enrolment summary by class and gender', 'Learners', 'students.view', [], 'Active learners per class and stream, split by gender.')
def enrolment_summary(p):
    data = defaultdict(lambda: {'F': 0, 'M': 0, 'OTHER': 0, '': 0})
    for r in Student.objects.filter(status='ACTIVE').values('class_level__name', 'stream__name', 'gender').annotate(n=Count('id')):
        data[(r['class_level__name'], r['stream__name'] or '')][r['gender'] or ''] += r['n']
    rows, tf, tm, tt = [], 0, 0, 0
    for (cls, stream), g in sorted(data.items()):
        total = sum(g.values())
        rows.append([cls, stream, g['F'], g['M'], g['OTHER'] + g[''], total])
        tf, tm, tt = tf + g['F'], tm + g['M'], tt + total
    return result(['Class', 'Stream', 'Girls', 'Boys', 'Other / not set', 'Total'], rows, ['Total', '', tf, tm, tt - tf - tm, tt])


@report('guardian_contacts', 'Parent / guardian contacts', 'Learners', 'guardians.view', ['class_level', 'stream'], 'Each learner with parent names and phone numbers.')
def guardian_contacts(p):
    rows = []
    for s in _students(p).filter(status='ACTIVE').prefetch_related('guardians').order_by('class_level__name', 'stream__name', 'last_name'):
        gs = list(s.guardians.all()) or [None]
        for g in gs:
            rows.append([s.admission_number, s.full_name, f'{s.class_level} {s.stream.name if s.stream else ""}'.strip(),
                         g.full_name if g else '—', g.relationship if g else '', g.phone if g else '', g.email if g else ''])
    return result(['Adm. no.', 'Learner', 'Class', 'Parent / guardian', 'Relationship', 'Phone', 'Email'], rows)


@report('admissions_register', 'Admissions register (by date)', 'Learners', 'students.view', ['date_from', 'date_to', 'class_level'], 'Learners admitted within a date range.')
def admissions_register(p):
    qs = _students(p).filter(admission_date__gte=p['date_from'], admission_date__lte=p['date_to']).order_by('admission_date', 'admission_number')
    rows = [[s.admission_date, s.admission_number, s.full_name, s.get_gender_display(), str(s.class_level), s.get_status_display()] for s in qs]
    return result(['Admitted', 'Adm. no.', 'Name', 'Gender', 'Class', 'Status'], rows, notes=f'{len(rows)} learner(s) admitted.')


@report('leavers', 'Leavers and transfers', 'Learners', 'students.view', ['class_level'], 'Learners who are transferred, completed or inactive.')
def leavers(p):
    qs = _students(p).exclude(status='ACTIVE').order_by('status', 'last_name')
    return result(['Adm. no.', 'Name', 'Class', 'Status', 'Notes'], [[s.admission_number, s.full_name, str(s.class_level), s.get_status_display(), s.notes[:120]] for s in qs])


# ============================================================ ATTENDANCE
@report('daily_attendance', 'Daily attendance summary', 'Attendance', 'attendance.view', ['on_date'], 'Present, absent, late and excused per class for one day.')
def daily_attendance(p):
    day = p['on_date']
    rec = AttendanceRecord.objects.filter(date=day).values('student__class_level__name', 'student__stream__name', 'status').annotate(n=Count('id'))
    data = defaultdict(lambda: defaultdict(int))
    for r in rec:
        data[(r['student__class_level__name'], r['student__stream__name'] or '')][r['status']] += r['n']
    enrolled = {(r['class_level__name'], r['stream__name'] or ''): r['n'] for r in Student.objects.filter(status='ACTIVE').values('class_level__name', 'stream__name').annotate(n=Count('id'))}
    rows, tot = [], [0, 0, 0, 0, 0, 0]
    for key in sorted(set(enrolled) | set(data)):
        d = data[key]
        marked = sum(d.values())
        row = [enrolled.get(key, 0), d['PRESENT'], d['ABSENT'], d['LATE'], d['EXCUSED'], enrolled.get(key, 0) - marked]
        tot = [a + b for a, b in zip(tot, row)]
        rows.append([key[0], key[1]] + row + [_pct(d['PRESENT'] + d['LATE'], marked)])
    return result(['Class', 'Stream', 'Enrolled', 'Present', 'Absent', 'Late', 'Excused', 'Not marked', '% present'], rows,
                  ['Total', ''] + tot + [_pct(tot[1] + tot[3], tot[1] + tot[2] + tot[3] + tot[4])], subtitle=day.strftime('%A %d %B %Y'))


@report('learner_attendance', 'Attendance by learner', 'Attendance', 'attendance.view', ['date_from', 'date_to', 'class_level', 'stream'], 'Days present and attendance rate for each learner.')
def learner_attendance(p):
    rows = []
    for s in _students(p).filter(status='ACTIVE').order_by('class_level__name', 'last_name'):
        recs = AttendanceRecord.objects.filter(student=s, date__gte=p['date_from'], date__lte=p['date_to'])
        agg = {r['status']: r['n'] for r in recs.values('status').annotate(n=Count('id'))}
        total = sum(agg.values())
        rows.append([s.admission_number, s.full_name, str(s.class_level), total, agg.get('PRESENT', 0), agg.get('LATE', 0), agg.get('ABSENT', 0),
                     agg.get('EXCUSED', 0), _pct(agg.get('PRESENT', 0) + agg.get('LATE', 0), total)])
    return result(['Adm. no.', 'Learner', 'Class', 'Days marked', 'Present', 'Late', 'Absent', 'Excused', '% attendance'], rows)


@report('chronic_absentees', 'Chronic absentees', 'Attendance', 'attendance.view', ['date_from', 'date_to', 'class_level', 'threshold'], 'Learners whose attendance is below the threshold (default 90%).')
def chronic_absentees(p):
    limit = float(p.get('threshold') or 90)
    base = learner_attendance(p)
    rows = [r + [] for r in base['rows'] if r[3] and r[8] < limit]
    rows.sort(key=lambda r: r[8])
    return result(base['columns'], rows, notes=f'{len(rows)} learner(s) below {limit:g}% attendance. Consider contacting their parents.')


# ============================================================ ACADEMICS
def _exam_matrix(exam, stream=None):
    subjects = list(Subject.objects.filter(class_level=exam.class_level).order_by('name').distinct())
    students = Student.objects.filter(class_level=exam.class_level, status='ACTIVE').select_related('stream')
    if stream:
        students = students.filter(stream=stream)
    marks = {(m.student_id, m.subject_id): m.score for m in Mark.objects.filter(examination=exam)}
    return subjects, list(students), marks


@report('mark_sheet', 'Mark sheet and class ranking', 'Academics', 'exams.view', ['exam', 'stream'], 'All learners × all learning areas for one assessment, with totals, mean and position.', landscape=True)
def mark_sheet(p):
    exam = p['exam']
    subjects, students, marks = _exam_matrix(exam, p.get('stream'))
    rows = []
    for s in students:
        scores = [marks.get((s.pk, sub.pk)) for sub in subjects]
        got = [x for x in scores if x is not None]
        total = sum(got, ZERO)
        mean = (total / len(got)) if got else None
        rows.append([s.admission_number, s.full_name, s.stream.name if s.stream else ''] + [x if x is not None else '–' for x in scores]
                    + [total, round(mean, 2) if mean is not None else '–', _grade(float(mean) / exam.maximum_marks * 100) if mean is not None else ''])
    rows.sort(key=lambda r: (-(r[-2] if r[-2] != '–' else -1)))
    for i, r in enumerate(rows, 1):
        r.append(i)
    sub_means = []
    for i, sub in enumerate(subjects):
        vals = [marks[(s.pk, sub.pk)] for s in students if (s.pk, sub.pk) in marks]
        sub_means.append(round(sum(vals) / len(vals), 1) if vals else '–')
    return result(['Adm. no.', 'Name', 'Stream'] + [s.code or s.name[:12] for s in subjects] + ['Total', 'Mean', 'Grade', 'Position'], rows,
                  ['', 'Subject mean', ''] + sub_means + ['', '', '', ''], subtitle=f'{exam.name} · {exam.class_level} · out of {exam.maximum_marks}')


@report('subject_analysis', 'Subject (learning area) analysis', 'Academics', 'exams.view', ['exam', 'stream'], 'Mean, highest, lowest and grade distribution per learning area.', landscape=True)
def subject_analysis(p):
    exam = p['exam']
    subjects, students, marks = _exam_matrix(exam, p.get('stream'))
    bands = list(GradeBand.objects.order_by('-minimum'))
    rows = []
    for sub in subjects:
        vals = [marks[(s.pk, sub.pk)] for s in students if (s.pk, sub.pk) in marks]
        dist = []
        for b in bands:
            dist.append(sum(1 for v in vals if b.minimum <= Decimal(v) / exam.maximum_marks * 100 <= b.maximum))
        mean = (sum(vals) / len(vals)) if vals else None
        rows.append([sub.name, len(vals), round(mean, 2) if mean is not None else '–', max(vals) if vals else '–', min(vals) if vals else '–',
                     _grade(float(mean) / exam.maximum_marks * 100) if mean is not None else ''] + dist)
    rows.sort(key=lambda r: -(r[2] if r[2] != '–' else -1))
    return result(['Learning area', 'Entries', 'Mean', 'Highest', 'Lowest', 'Mean grade'] + [b.name for b in bands], rows,
                  notes='' if bands else 'Add grade bands under Term dates & setup to see grade distributions.', subtitle=f'{exam.name} · {exam.class_level}')


@report('term_ranking', 'Term performance ranking', 'Academics', 'exams.view', ['term', 'class_level', 'stream'], 'Average percentage across all assessments in the term, ranked.')
def term_ranking(p):
    marks = Mark.objects.filter(examination__term=p['term'], examination__class_level=p['class_level']).select_related('examination')
    if p.get('stream'):
        marks = marks.filter(student__stream=p['stream'])
    per = defaultdict(list)
    for m in marks:
        per[m.student_id].append(float(m.score) / m.examination.maximum_marks * 100)
    students = {s.pk: s for s in Student.objects.filter(pk__in=per.keys()).select_related('stream')}
    rows = [[students[k].admission_number, students[k].full_name, students[k].stream.name if students[k].stream else '', len(v), round(sum(v) / len(v), 1), _grade(sum(v) / len(v))]
            for k, v in per.items()]
    rows.sort(key=lambda r: -r[4])
    for i, r in enumerate(rows, 1):
        r.append(i)
    return result(['Adm. no.', 'Learner', 'Stream', 'Marks recorded', 'Average %', 'Grade', 'Position'], rows, subtitle=f'{p["class_level"]} · {p["term"]}')


@report('report_card_status', 'Report card progress', 'Academics', 'reportcards.view', ['term'], 'Draft, ready-for-review and published report cards per class.')
def report_card_status(p):
    from academics.models import ReportCard
    data = defaultdict(lambda: defaultdict(int))
    for r in ReportCard.objects.filter(term=p['term']).values('class_level__name', 'stream__name', 'status').annotate(n=Count('id')):
        data[(r['class_level__name'], r['stream__name'] or '')][r['status']] += r['n']
    rows = [[k[0], k[1], d['DRAFT'], d['REVIEW'], d['PUBLISHED'], sum(d.values()), _pct(d['PUBLISHED'], sum(d.values()))] for k, d in sorted(data.items())]
    return result(['Class', 'Stream', 'Draft', 'Ready for review', 'Published', 'Total', '% published'], rows)


@report('online_exam_summary', 'Online exam results summary', 'Academics', 'onlineexams.manage', ['date_from', 'date_to'], 'Participation and average score for each online exam.')
def online_exam_summary(p):
    from academics.models import OnlineExam
    rows = []
    for e in OnlineExam.objects.filter(created_at__date__gte=p['date_from'], created_at__date__lte=p['date_to']).select_related('class_level', 'subject'):
        att = e.attempts.exclude(status='IN_PROGRESS')
        agg = att.aggregate(avg=Avg('score'), n=Count('student', distinct=True))
        eligible = e.eligible_students().count()
        rows.append([e.title, str(e.class_level), e.subject.name, 'Practice' if e.is_practice else 'Official', eligible, agg['n'] or 0,
                     _pct(agg['n'] or 0, eligible), round(agg['avg'], 2) if agg['avg'] is not None else '–', e.total_marks])
    return result(['Exam', 'Class', 'Learning area', 'Type', 'Eligible', 'Sat', '% sat', 'Average score', 'Out of'], rows)


# ============================================================ FEES & RECEIVABLES
def _allocated(qs_charges):
    return PaymentAllocation.objects.filter(charge__in=qs_charges, payment__status='ACTIVE').aggregate(t=Sum('amount'))['t'] or ZERO


@report('fee_collection_summary', 'Fee collection summary by class', 'Fees & receivables', 'finance.view', ['term'], 'Billed, collected and outstanding fees per class for a term.')
def fee_collection_summary(p):
    rows, tb, tc = [], ZERO, ZERO
    for cls in ClassLevel.objects.order_by('name'):
        charges = FeeCharge.objects.filter(term=p['term'], student__class_level=cls)
        billed = _d(charges.aggregate(t=Sum('amount'))['t'])
        if not billed:
            continue
        collected = _allocated(charges)
        learners = charges.values('student').distinct().count()
        rows.append([cls.name, learners, billed, collected, billed - collected, _pct(collected, billed)])
        tb, tc = tb + billed, tc + collected
    unallocated = _d(Payment.objects.filter(term=p['term'], status='ACTIVE').aggregate(t=Sum('amount'))['t']) - _d(PaymentAllocation.objects.filter(payment__term=p['term'], payment__status='ACTIVE').aggregate(t=Sum('amount'))['t'])
    return result(['Class', 'Learners billed', 'Billed', 'Collected', 'Outstanding', '% collected'], rows, ['Total', '', tb, tc, tb - tc, _pct(tc, tb)],
                  notes=f'Unallocated receipts (credits) for the term: KES {unallocated:,.2f}.' if unallocated else '', subtitle=str(p['term']))


@report('fee_balances', 'Fee balances by learner (defaulters list)', 'Fees & receivables', 'finance.view', ['class_level', 'stream', 'min_balance'], 'Each learner\'s total billed, paid and balance. Use minimum balance to list defaulters.')
def fee_balances(p):
    floor = Decimal(str(p.get('min_balance') or '0.01'))
    rows, tot = [], [ZERO, ZERO, ZERO]
    for s in _students(p).filter(status='ACTIVE').prefetch_related('guardians').order_by('class_level__name', 'last_name'):
        billed = _d(FeeCharge.objects.filter(student=s).aggregate(t=Sum('amount'))['t'])
        paid = _d(Payment.objects.filter(student=s, status='ACTIVE').aggregate(t=Sum('amount'))['t'])
        bal = billed - paid
        if bal < floor:
            continue
        g = s.guardians.first()
        rows.append([s.admission_number, s.full_name, f'{s.class_level} {s.stream.name if s.stream else ""}'.strip(), billed, paid, bal, g.phone if g else ''])
        tot = [tot[0] + billed, tot[1] + paid, tot[2] + bal]
    rows.sort(key=lambda r: -r[5])
    return result(['Adm. no.', 'Learner', 'Class', 'Billed', 'Paid', 'Balance', 'Parent phone'], rows, ['Total', f'{len(rows)} learners', ''] + tot + [''])


@report('aged_debtors', 'Aged receivables (fees)', 'Fees & receivables', 'finance.view', ['as_at'], 'Unpaid fee charges by age from due date: current, 31–90, 91–180, over 180 days (supports IPSAS impairment review).')
def aged_debtors(p):
    as_at = p['as_at']
    buckets = defaultdict(lambda: [ZERO] * 5)
    for c in FeeCharge.objects.filter(created_at__date__lte=as_at).select_related('student__class_level'):
        paid = PaymentAllocation.objects.filter(charge=c, payment__status='ACTIVE', payment__payment_date__lte=as_at).aggregate(t=Sum('amount'))['t'] or ZERO
        due = c.amount - paid
        if due <= 0:
            continue
        age = (as_at - (c.due_date or c.created_at.date())).days
        idx = 0 if age <= 30 else 1 if age <= 90 else 2 if age <= 180 else 3
        b = buckets[c.student]
        b[idx] += due
        b[4] += due
    rows = [[s.admission_number, s.full_name, str(s.class_level)] + v for s, v in sorted(buckets.items(), key=lambda kv: -kv[1][4])]
    totals = [sum((r[i] for r in rows), ZERO) for i in range(3, 8)]
    return result(['Adm. no.', 'Learner', 'Class', '0–30 days', '31–90 days', '91–180 days', 'Over 180 days', 'Total'], rows,
                  ['Total', '', ''] + totals, subtitle=f'As at {as_at:%d %B %Y}')


@report('daily_collections', 'Daily collections by payment method', 'Fees & receivables', 'finance.view', ['date_from', 'date_to'], 'Fee receipts per day split by cash, M-Pesa, bank and cheque.')
def daily_collections(p):
    methods = [m for m, _ in Payment.METHOD]
    data = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in Payment.objects.filter(status='ACTIVE', payment_date__gte=p['date_from'], payment_date__lte=p['date_to']).values('payment_date', 'method').annotate(t=Sum('amount'), n=Count('id')):
        data[r['payment_date']][r['method']] += r['t']
    rows = [[d] + [v[m] for m in methods] + [sum(v.values(), ZERO)] for d, v in sorted(data.items())]
    totals = ['Total'] + [sum((r[i + 1] for r in rows), ZERO) for i in range(len(methods) + 1)]
    return result(['Date'] + [dict(Payment.METHOD)[m] for m in methods] + ['Total'], rows, totals)


@report('receipts_register', 'Receipts register', 'Fees & receivables', 'finance.view', ['date_from', 'date_to', 'method'], 'Every receipt issued in the period, including reversals.', landscape=True)
def receipts_register(p):
    qs = Payment.objects.filter(payment_date__gte=p['date_from'], payment_date__lte=p['date_to']).select_related('student', 'received_by').order_by('payment_date', 'receipt_number')
    if p.get('method'):
        qs = qs.filter(method=p['method'])
    rows = [[x.payment_date, x.receipt_number, x.student.admission_number, x.student.full_name, x.get_method_display(), x.reference,
             x.amount if x.status == 'ACTIVE' else ZERO, x.get_status_display(), x.received_by.get_username() if x.received_by else 'M-Pesa auto'] for x in qs]
    return result(['Date', 'Receipt', 'Adm. no.', 'Learner', 'Method', 'Reference', 'Amount', 'Status', 'Received by'], rows,
                  ['Total', f'{len(rows)} receipts', '', '', '', '', sum((r[6] for r in rows), ZERO), '', ''])


@report('mpesa_collections', 'M-Pesa collections', 'Fees & receivables', 'finance.view', ['date_from', 'date_to'], 'All M-Pesa payments received, receipted or awaiting matching.', landscape=True)
def mpesa_collections(p):
    from fintech.models import MpesaTransaction
    qs = MpesaTransaction.objects.filter(trans_time__date__gte=p['date_from'], trans_time__date__lte=p['date_to']).select_related('student', 'payment')
    rows = [[timezone.localtime(t.trans_time).strftime('%Y-%m-%d %H:%M'), t.trans_id, t.get_source_display(), t.payer_name or t.msisdn, t.bill_ref,
             t.amount, t.get_status_display(), t.student.full_name if t.student else '', t.payment.receipt_number if t.payment else ''] for t in qs]
    received = sum((r[5] for r in rows if r[6] != 'Duplicate'), ZERO)
    return result(['Time', 'M-Pesa code', 'Source', 'Payer', 'Account no.', 'Amount', 'Status', 'Learner', 'Receipt'], rows,
                  ['Total', f'{len(rows)} transactions', '', '', '', received, '', '', ''])


@report('fee_structure_summary', 'Fee structures', 'Fees & receivables', 'finance.view', ['term'], 'Fee items and amounts per class for the term.')
def fee_structure_summary(p):
    rows = []
    for fs in FeeStructure.objects.filter(term=p['term']).select_related('class_level').prefetch_related('lines__fee_item'):
        for line in fs.lines.all():
            rows.append([fs.class_level.name, fs.name, line.fee_item.name, line.amount, line.due_date])
        rows.append([fs.class_level.name, fs.name, 'TOTAL', fs.total_amount, ''])
    return result(['Class', 'Structure', 'Fee item', 'Amount', 'Due'], rows)


# ============================================================ ACCOUNTS
@report('trial_balance', 'Trial balance', 'Accounts', 'finance.view', ['as_at'], 'Debit and credit totals per ledger account from posted journals.')
def trial_balance(p):
    rows, td, tc = [], ZERO, ZERO
    for r in (JournalLine.objects.filter(entry__status__in=['POSTED', 'REVERSED'], entry__entry_date__lte=p['as_at'])
              .values('account__code', 'account__name', 'account__account_type').annotate(dr=Sum('debit'), cr=Sum('credit')).order_by('account__code')):
        net = (r['dr'] or ZERO) - (r['cr'] or ZERO)
        dr, cr = (net, ZERO) if net >= 0 else (ZERO, -net)
        if dr or cr:
            rows.append([r['account__code'], r['account__name'], r['account__account_type'].title(), dr, cr])
            td, tc = td + dr, tc + cr
    return result(['Code', 'Account', 'Type', 'Debit', 'Credit'], rows, ['', 'Total', '', td, tc],
                  notes='Balanced.' if td == tc else f'NOT balanced: difference {td - tc:,.2f}', subtitle=f'As at {p["as_at"]:%d %B %Y}')


@report('general_ledger', 'General ledger detail', 'Accounts', 'finance.view', ['account', 'date_from', 'date_to'], 'Every posting to an account with a running balance.', landscape=True)
def general_ledger(p):
    acct = p['account']
    sign = 1 if acct.account_type in ('ASSET', 'EXPENSE') else -1
    before = JournalLine.objects.filter(account=acct, entry__status__in=['POSTED', 'REVERSED'], entry__entry_date__lt=p['date_from']).aggregate(dr=Sum('debit'), cr=Sum('credit'))
    bal = sign * ((before['dr'] or ZERO) - (before['cr'] or ZERO))
    rows = [['', '', 'Balance brought forward', '', '', bal]]
    lines = (JournalLine.objects.filter(account=acct, entry__status__in=['POSTED', 'REVERSED'], entry__entry_date__gte=p['date_from'], entry__entry_date__lte=p['date_to'])
             .select_related('entry').order_by('entry__entry_date', 'entry_id', 'pk'))
    tdr = tcr = ZERO
    for l in lines:
        bal += sign * (l.debit - l.credit)
        tdr, tcr = tdr + l.debit, tcr + l.credit
        rows.append([l.entry.entry_date, l.entry.entry_number, (l.description or l.entry.description)[:90], l.debit or '', l.credit or '', bal])
    return result(['Date', 'Journal', 'Description', 'Debit', 'Credit', 'Balance'], rows, ['', '', 'Totals / closing balance', tdr, tcr, bal],
                  subtitle=f'{acct.code} {acct.name}')


@report('expenditure_by_category', 'Expenditure by category and payment method', 'Accounts', 'finance.view', ['date_from', 'date_to'], 'Expenses recorded in the period, grouped by category.')
def expenditure_by_category(p):
    methods = [m for m, _ in Expense.PAYMENT_METHOD]
    data = defaultdict(lambda: defaultdict(lambda: ZERO))
    for r in Expense.objects.filter(date__gte=p['date_from'], date__lte=p['date_to']).values('category', 'payment_method').annotate(t=Sum('amount')):
        data[r['category']][r['payment_method']] += r['t']
    rows = [[c] + [v[m] for m in methods] + [sum(v.values(), ZERO)] for c, v in sorted(data.items())]
    totals = ['Total'] + [sum((r[i + 1] for r in rows), ZERO) for i in range(len(methods) + 1)]
    return result(['Category'] + [dict(Expense.PAYMENT_METHOD)[m] for m in methods] + ['Total'], rows, totals)


@report('supplier_payments', 'Supplier payments (paid vouchers)', 'Accounts', 'finance.view', ['date_from', 'date_to'], 'Payment vouchers paid in the period.', landscape=True)
def supplier_payments(p):
    qs = PaymentVoucher.objects.filter(status='PAID', voucher_date__gte=p['date_from'], voucher_date__lte=p['date_to']).select_related('supplier', 'approved_by', 'paid_by')
    rows = [[v.voucher_date, v.voucher_number, v.supplier.name if v.supplier else '—', v.description[:80], v.get_method_display(), v.reference, v.amount,
             v.approved_by.get_username() if v.approved_by else '', v.paid_by.get_username() if v.paid_by else ''] for v in qs]
    return result(['Date', 'Voucher', 'Supplier', 'Description', 'Method', 'Reference', 'Amount', 'Approved by', 'Paid by'], rows,
                  ['Total', '', '', '', '', '', sum((r[6] for r in rows), ZERO), '', ''])


@report('budget_utilisation', 'Budget utilisation', 'Accounts', 'finance.view', ['budget'], 'Final budget, actual and % used per account (see IPSAS 24 statement for the formal format).')
def budget_utilisation(p):
    from fintech.ipsas import budget_vs_actual
    bva = budget_vs_actual(p['budget'])
    rows = []
    for key, label in (('income', 'Revenue'), ('expense', 'Expenditure')):
        for r in bva[key]['rows']:
            rows.append([label, f'{r["account"].code} {r["account"].name}', r['original'], r['final'], r['actual'], r['variance'], r['pct'] if r['pct'] is not None else '–'])
        rows.append([label, 'TOTAL', bva[key]['original'], bva[key]['final'], bva[key]['actual'], bva[key]['variance'], ''])
    return result(['Section', 'Account', 'Original', 'Final', 'Actual', 'Variance', '% used'], rows, subtitle=p['budget'].name)


@report('fixed_asset_register', 'Fixed asset register', 'Accounts', 'finance.view', ['as_at'], 'Every asset with cost, accumulated depreciation and net book value (IPSAS 17).', landscape=True)
def fixed_asset_register(p):
    from fintech.models import FixedAsset
    rows, tc, td = [], ZERO, ZERO
    for a in FixedAsset.objects.filter(acquisition_date__lte=p['as_at']).order_by('category', 'tag'):
        rows.append([a.tag, a.description, a.get_category_display(), a.location, a.acquisition_date, a.cost, a.accumulated_depreciation, a.net_book_value, a.get_status_display()])
        if a.status == 'IN_USE':
            tc, td = tc + a.cost, td + a.accumulated_depreciation
    return result(['Tag', 'Description', 'Category', 'Location', 'Acquired', 'Cost', 'Acc. depreciation', 'NBV', 'Status'], rows,
                  ['In use', '', '', '', '', tc, td, tc - td, ''])


@report('grants_register', 'Grants, capitation and donations register', 'Accounts', 'finance.view', ['date_from', 'date_to'], 'Non-exchange receipts and how each was recognised (IPSAS 23).')
def grants_register(p):
    from fintech.models import GrantReceipt
    rows, total = [], ZERO
    for g in GrantReceipt.objects.filter(date__gte=p['date_from'], date__lte=p['date_to']).order_by('date'):
        treat = 'Revenue' if not g.conditional else (f'Recognised {g.recognised_on:%d %b %Y}' if g.recognised_on else 'Liability (conditions unmet)')
        rows.append([g.date, g.grantor, g.get_grantor_type_display(), g.reference, g.amount, treat])
        total += g.amount
    return result(['Date', 'Grantor', 'Type', 'Reference', 'Amount', 'Treatment'], rows, ['Total', '', '', '', total, ''])


@report('receivables_ageing', 'Fee receivables ageing and impairment', 'Fees & receivables', 'finance.view', ['as_at'], 'Outstanding fees by age with the impairment allowance required.')
def receivables_ageing(p):
    from fintech.assets import impairment_target, settings_for, current_allowance
    from school.tenant import get_current_school_id
    from school.models import SchoolProfile
    s = settings_for(SchoolProfile.objects.get(pk=get_current_school_id()))
    lines, target = impairment_target(s, p['as_at'])
    rows = [[l, g, f'{r}%', a] for l, g, r, a in lines]
    return result(['Age', 'Gross outstanding', 'Rate', 'Allowance'], rows, ['Total', sum((l[1] for l in lines), ZERO), '', target],
                  notes=f'Allowance currently booked in the ledger: {current_allowance(p["as_at"]):,.2f}')


# ============================================================ TRANSPORT
@report('transport_collections', 'Transport billing and collections by route', 'Transport', 'transport.view', ['term'], 'Transport billed, paid and outstanding per route.')
def transport_collections(p):
    rows, t = [], [0, ZERO, ZERO]
    for route in TransportRoute.objects.order_by('name'):
        inv = TransportInvoice.objects.filter(term=p['term'], assignment__route=route).exclude(status='CANCELLED')
        billed = _d(inv.aggregate(t=Sum('amount_due'))['t'])
        if not billed:
            continue
        paid = sum((i.paid_amount for i in inv), ZERO)
        rows.append([route.code, route.name, inv.count(), billed, paid, billed - paid, _pct(paid, billed)])
        t = [t[0] + inv.count(), t[1] + billed, t[2] + paid]
    return result(['Code', 'Route', 'Learners billed', 'Billed', 'Paid', 'Outstanding', '% collected'], rows, ['', 'Total', t[0], t[1], t[2], t[1] - t[2], _pct(t[2], t[1])])


@report('transport_roster', 'Transport roster by route and pickup point', 'Transport', 'transport.view', [], 'Number of learners per route, pickup point and trip type.')
def transport_roster(p):
    data = defaultdict(lambda: defaultdict(int))
    for r in StudentTransportAssignment.objects.filter(status='ACTIVE').values('route__code', 'route__name', 'pickup_stop__name', 'trip_type').annotate(n=Count('id')):
        data[(r['route__code'], r['route__name'], r['pickup_stop__name'] or '—')][r['trip_type']] += r['n']
    rows = [[k[0], k[1], k[2], d['TWO_WAY'], d['MORNING'], d['EVENING'], sum(d.values())] for k, d in sorted(data.items())]
    return result(['Code', 'Route', 'Pickup point', 'Two-way', 'Morning only', 'Evening only', 'Total'], rows,
                  ['', 'Total', '', sum(r[3] for r in rows), sum(r[4] for r in rows), sum(r[5] for r in rows), sum(r[6] for r in rows)])


@report('fare_schedule', 'Fare schedule', 'Transport', 'transport.view', ['term'], 'Termly fares per route, pickup point and trip type.')
def fare_schedule(p):
    rows = [[f.route.code, f.route.name, f.stop.name if f.stop else 'Whole route', f.get_trip_type_display(), f.amount, f.due_date]
            for f in TransportFare.objects.filter(term=p['term']).select_related('route', 'stop').order_by('route__name', 'stop__order', 'trip_type')]
    return result(['Code', 'Route', 'Pickup point', 'Trip', 'Fare', 'Due'], rows)


# ============================================================ LIBRARY
@report('books_on_loan', 'Books on loan', 'Library', 'library.view', [], 'All books currently issued, with due dates.')
def books_on_loan(p):
    today = timezone.localdate()
    qs = Loan.objects.filter(returned_at__isnull=True).select_related('copy__book', 'student__class_level', 'staff').order_by('due_date')
    return result(['Accession', 'Title', 'Borrower', 'Class / staff', 'Issued', 'Due', 'Days overdue'],
                  [[l.copy.accession_number, l.copy.book.title, l.borrower_name, str(l.student.class_level) if l.student_id else 'Staff', l.issued_at, l.due_date, max(0, (today - l.due_date).days)] for l in qs])


@report('library_stock', 'Library stock', 'Library', 'library.view', [], 'Titles with copies: total, available, on loan, lost or damaged.')
def library_stock(p):
    rows = []
    for b in Book.objects.order_by('title'):
        c = {r['status']: r['n'] for r in b.copies.values('status').annotate(n=Count('id'))}
        rows.append([b.title, b.author, b.category, sum(c.values()), c.get('AVAILABLE', 0), c.get('BORROWED', 0), c.get('LOST', 0) + c.get('DAMAGED', 0)])
    return result(['Title', 'Author', 'Category', 'Copies', 'Available', 'On loan', 'Lost / damaged'], rows,
                  ['Total', '', ''] + [sum(r[i] for r in rows) for i in range(3, 7)])


@report('overdue_books', 'Overdue books', 'Library', 'library.view', ['class_level'], 'Books past their due date, with the borrower and parent phone, longest overdue first.')
def overdue_books(p):
    today = timezone.localdate()
    qs = Loan.objects.filter(returned_at__isnull=True, due_date__lt=today).select_related('copy__book', 'student__class_level', 'student__stream', 'staff').prefetch_related('student__guardians').order_by('due_date')
    if p.get('class_level'):
        qs = qs.filter(student__class_level=p['class_level'])
    rows = []
    for l in qs:
        if l.student_id:
            g = next((g for g in l.student.guardians.all() if g.phone), None)
            rows.append([l.copy.accession_number, l.copy.book.title, l.student.full_name, f'{l.student.class_level} {l.student.stream or ""}', l.due_date, (today - l.due_date).days, g.phone if g else ''])
        else:
            rows.append([l.copy.accession_number, l.copy.book.title, l.staff.full_name, 'Staff', l.due_date, (today - l.due_date).days, l.staff.phone or ''])
    return result(['Accession', 'Title', 'Borrower', 'Class', 'Due', 'Days overdue', 'Phone'], rows, notes=f'{len(rows)} overdue book(s).')


@report('borrowing_history', 'Borrowing history', 'Library', 'library.view', ['borrower', 'date_from', 'date_to'], 'Books borrowed by one learner (or by everyone, learners and staff, in a period), with return dates and fines.')
def borrowing_history(p):
    s = p.get('borrower')
    qs = Loan.objects.select_related('copy__book', 'student', 'staff').order_by('-issued_at')
    qs = qs.filter(student=s) if s else qs.filter(issued_at__gte=p['date_from'], issued_at__lte=p['date_to'])[:1000]
    rows = [[l.borrower_name, l.copy.accession_number, l.copy.book.title, l.issued_at, l.due_date, l.returned_at or 'On loan', l.fine_amount] for l in qs]
    return result(['Borrower', 'Accession', 'Title', 'Issued', 'Due', 'Returned', 'Fine'], rows, ['Total', '', '', '', '', '', sum((r[6] for r in rows), ZERO)],
                  subtitle=f'{s.full_name} ({s.admission_number})' if s else 'All borrowers')


@report('library_usage', 'Library usage by class', 'Library', 'library.view', ['date_from', 'date_to'], 'Books issued per class in a period, borrowers and overdue returns.')
def library_usage(p):
    qs = Loan.objects.filter(issued_at__gte=p['date_from'], issued_at__lte=p['date_to'], student__isnull=False).select_related('student__class_level')
    agg = defaultdict(lambda: [0, set(), 0])
    for l in qs:
        k = str(l.student.class_level)
        agg[k][0] += 1
        agg[k][1].add(l.student_id)
        if l.returned_at and l.returned_at > l.due_date:
            agg[k][2] += 1
    rows = [[k, v[0], len(v[1]), v[2]] for k, v in sorted(agg.items())]
    return result(['Class', 'Books issued', 'Learners who borrowed', 'Returned late'], rows, ['Total', sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)])


# ============================================================ CLUBS & WELFARE
@report('club_members', 'Club membership list', 'Clubs & welfare', 'clubs.view', ['club', 'class_level'], 'Members of each club or society with their role, class and attendance at activities.')
def club_members(p):
    from welfare.models import ClubMember, ClubActivity
    qs = ClubMember.objects.select_related('club', 'student__class_level', 'student__stream').order_by('club__name', 'student__last_name')
    if p.get('club'):
        qs = qs.filter(club=p['club'])
    if p.get('class_level'):
        qs = qs.filter(student__class_level=p['class_level'])
    taken = defaultdict(int)
    for cid in ClubActivity.objects.filter(attendees__isnull=False).values_list('club_id', flat=True).distinct():
        taken[cid] = ClubActivity.objects.filter(club_id=cid, attendees__isnull=False).distinct().count()
    went = defaultdict(int)
    for cid, sid in ClubActivity.attendees.through.objects.values_list('clubactivity__club_id', 'student_id'):
        went[(cid, sid)] += 1
    rows = []
    for m in qs:
        t = taken.get(m.club_id, 0)
        rows.append([m.club.name, m.student.admission_number, m.student.full_name, f'{m.student.class_level} {m.student.stream or ""}', m.get_role_display(), m.joined,
                     f'{went.get((m.club_id, m.student_id), 0)}/{t}' if t else '—'])
    return result(['Club', 'Adm', 'Learner', 'Class', 'Role', 'Joined', 'Activities attended'], rows, notes=f'{len(rows)} membership(s).')


@report('club_participation', 'Clubs and societies participation', 'Clubs & welfare', 'clubs.view', ['date_from', 'date_to'], 'Per club: patrons, members, activities held and average attendance.')
def club_participation(p):
    from welfare.models import Club
    rows = []
    active = Student.objects.filter(status='ACTIVE').count()
    for c in Club.objects.prefetch_related('assistant_patrons').select_related('patron').order_by('name'):
        members = c.members.count()
        acts = c.activities.filter(date__gte=p['date_from'], date__lte=p['date_to'])
        counted = [a.attendance for a in acts if a.attendance]
        avg = round(sum(counted) / len(counted), 1) if counted else ''
        rows.append([c.name, c.get_kind_display(), ', '.join(c.patron_names) or '—', members, acts.count(), avg, f'{round(avg / members * 100)}%' if avg and members else ''])
    in_any = Student.objects.filter(status='ACTIVE', club_memberships__isnull=False).distinct().count()
    return result(['Club', 'Type', 'Patron(s)', 'Members', 'Activities', 'Average attendance', 'Turn-out'], rows,
                  notes=f'{in_any} of {active} active learners belong to at least one club ({_pct(in_any, active)}%).')


@report('discipline_summary', 'Discipline cases summary', 'Clubs & welfare', 'discipline.view', ['date_from', 'date_to', 'class_level'], 'Cases by category and severity in a period.')
def discipline_summary(p):
    from welfare.models import DisciplineCase
    qs = DisciplineCase.objects.filter(date__gte=p['date_from'], date__lte=p['date_to'])
    if p.get('class_level'):
        qs = qs.filter(student__class_level=p['class_level'])
    labels = dict(DisciplineCase.CATEGORY)
    rows = []
    for r in qs.values('category').annotate(n=Count('id'), major=Count('id', filter=Q(severity='MAJOR')), open=Count('id', filter=Q(status='OPEN'))).order_by('-n'):
        rows.append([labels.get(r['category'], r['category']), r['n'], r['major'], r['open']])
    return result(['Category', 'Cases', 'Major', 'Still open'], rows, ['Total', sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)])


@report('boarders_list', 'Boarders by hostel', 'Clubs & welfare', 'boarding.view', ['hostel', 'class_level'], 'Learners in each hostel with room, bed and parent phone.')
def boarders_list(p):
    from boarding.models import Allocation
    qs = Allocation.objects.filter(active=True).select_related('hostel', 'room', 'student__class_level', 'student__stream').prefetch_related('student__guardians').order_by('hostel__name', 'room__name', 'bed')
    if p.get('hostel'):
        qs = qs.filter(hostel=p['hostel'])
    if p.get('class_level'):
        qs = qs.filter(student__class_level=p['class_level'])
    rows = []
    for a in qs:
        g = next((g for g in a.student.guardians.all() if g.phone), None)
        rows.append([a.hostel.name, a.room.name if a.room else '', a.bed, a.student.admission_number, a.student.full_name, f'{a.student.class_level} {a.student.stream or ""}', g.phone if g else ''])
    return result(['Hostel', 'Room', 'Bed', 'Adm', 'Learner', 'Class', 'Parent phone'], rows, notes=f'{len(rows)} boarder(s).')


# ============================================================ STAFF
@report('staff_list', 'Staff list', 'Staff', 'staff.view', [], 'All active staff with roles and contacts.')
def staff_list(p):
    qs = StaffMember.objects.filter(active=True).order_by('department', 'full_name')
    return result(['Staff no.', 'Name', 'Role', 'Department', 'Phone', 'Email', 'Joined'],
                  [[s.staff_number, s.full_name, s.role, s.department, s.phone, s.email, s.date_joined] for s in qs])


@report('leave_summary', 'Leave taken by staff', 'Staff', 'leave.approve', ['year'], 'Approved leave days per staff member and leave type in a calendar year.')
def leave_summary(p):
    from community.models import LeaveRequest, LeaveType
    types = list(LeaveType.objects.order_by('name'))
    data = defaultdict(lambda: defaultdict(int))
    for r in LeaveRequest.objects.filter(status='APPROVED', start_date__year=p['year']).values('staff__full_name', 'leave_type_id').annotate(d=Sum('days')):
        data[r['staff__full_name']][r['leave_type_id']] += r['d'] or 0
    rows = [[name] + [d[t.pk] for t in types] + [sum(d.values())] for name, d in sorted(data.items())]
    return result(['Staff'] + [t.name for t in types] + ['Total days'], rows, subtitle=str(p['year']))


# ============================================================ ADMISSIONS
@report('admissions_summary', 'Admission applications summary', 'Admissions', 'admissions.manage', ['date_from', 'date_to'], 'Applications received per class and their outcome.')
def admissions_summary(p):
    from community.models import AdmissionApplication
    statuses = [s for s, _ in AdmissionApplication.STATUS]
    data = defaultdict(lambda: defaultdict(int))
    for r in AdmissionApplication.objects.filter(created_at__date__gte=p['date_from'], created_at__date__lte=p['date_to']).values('class_applied__name', 'status').annotate(n=Count('id')):
        data[r['class_applied__name']][r['status']] += r['n']
    rows = [[c] + [d[s] for s in statuses] + [sum(d.values())] for c, d in sorted(data.items())]
    return result(['Class'] + [dict(AdmissionApplication.STATUS)[s] for s in statuses] + ['Total'], rows)
