"""Build personalised parent messages and the list of staff to tag."""
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from fintech.models import MpesaConfig
from school.funds import account, fees_balance
from school.models import Student, FeeCharge, Payment, SchoolMembership, StaffMember

LEADER_ROLES = {'principal': 'Principal', 'deputy-principal': 'Deputy Principal', 'dos': 'Director of Studies',
                'examination-officer': 'Examination Officer', 'school-admin': 'School administrator'}


def students_for(n):
    qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').prefetch_related('guardians')
    if n.scope == 'STUDENT':
        return qs.filter(pk=n.student_id) if n.student_id else qs.none()
    if n.scope == 'STREAM':
        return qs.filter(stream_id=n.stream_id) if n.stream_id else qs.none()
    if n.scope == 'CLASS':
        return qs.filter(class_level_id=n.class_level_id) if n.class_level_id else qs.none()
    if n.scope == 'CLUB':
        return qs.filter(club_memberships__club_id=n.club_id).distinct() if n.club_id else qs.none()
    if n.scope == 'HOSTEL':
        return qs.filter(hostel_allocations__hostel_id=n.hostel_id, hostel_allocations__active=True).distinct() if n.hostel_id else qs.none()
    return qs


def fee_balance(student):
    """Main school fees only; transport is billed and reported separately."""
    return fees_balance(student)


def _results_line(student, analysis):
    if not analysis:
        return ''
    row = next((r for r in analysis['rows'] if r['student'].pk == student.pk), None)
    exam = analysis['exam']
    if not row:
        return f'{student.first_name}: no marks recorded in {exam.name}.'
    subj = {s.pk: s for s in analysis['subjects']}
    parts = [f"{(subj[sid].code or subj[sid].name[:4]).upper()} {e['score']:.0f} {e['grade']}" for sid, e in row['marks'].items() if sid in subj]
    pos = f", position {row['position']}/{analysis['size']}" if row.get('position') and analysis['settings'].show_positions_to_families else ''
    mean = f"mean {row['mean_grade']} ({row['mean_points']:.2f} pts)" if row.get('mean_points') is not None else ''
    return f"{student.first_name}'s {exam.name} results: {mean}{pos}. " + ', '.join(parts) + '.'


def _fees_line(student, n, paybill):
    acc = account(student)
    bal = acc['fees']['balance']
    bus, cfg = '', None
    for key, label, prefix in (('transport', 'Transport', 'T-'), ('others', 'Others', 'O-')):
        due = acc[key]['balance']
        if due > 0:
            cfg = cfg or MpesaConfig.objects.first()
            own = getattr(cfg, f'{key}_shortcode', '') if cfg else ''
            shortcode = own or paybill
            ref = student.admission_number if own and own != cfg.shortcode else f'{prefix}{student.admission_number}'
            bus += f' {label} (paid separately): KES {due:,.0f}' + (f', Paybill {shortcode}, account {ref}.' if shortcode else '.')
    if bal <= 0:
        return f'{student.first_name} ({student.admission_number}) has no fee balance{" (credit KES " + format(-bal, ",.0f") + ")" if bal < 0 else ""}. Thank you.' + bus
    pay = f' Pay via M-Pesa Paybill {paybill}, account {student.admission_number}.' if paybill else ''
    note = f' {n.fees_note}' if n.fees_note else ''
    return f'Fee balance for {student.first_name} ({student.admission_number}): KES {bal:,.0f} as at {timezone.localdate():%d/%m/%Y}.{note}{pay}{bus}'


def info_line(n):
    out = n.info_text.strip()
    if n.event_date:
        out += f" Date: {timezone.localtime(n.event_date):%a %d %b %Y, %I:%M %p}."
    if n.venue:
        out += f' Venue: {n.venue}.'
    return out.strip()


def compose(n, school, students, analysis=None, paybill=''):
    """Yield (guardian, student or None, body). Information-only goes once per parent; results/fees once per child."""
    per_child = n.include_results or n.include_fees
    seen = set()
    for s in students:
        for g in s.guardians.all():
            key = (g.pk, s.pk if per_child else None)
            if key in seen:
                continue
            seen.add(key)
            lines = [f'{school.name}: {n.title}.', f'Dear {g.full_name.split()[0]},']
            if n.include_info and info_line(n):
                lines.append(info_line(n))
            if n.include_results:
                lines.append(_results_line(s, analysis))
            if n.include_fees:
                lines.append(_fees_line(s, n, paybill))
            yield g, (s if per_child else None), ' '.join(x for x in lines if x)


def staff_to_tag(n, school, students):
    """Class teachers of every stream concerned, plus all school admins (principal, deputy, DOS, exam officer, administrators)."""
    from academics.models import ClassTeacher
    tags, seen = [], set()
    stream_ids = {s.stream_id for s in students if s.stream_id}
    for ct in ClassTeacher.objects.filter(stream_id__in=stream_ids).select_related('teacher', 'stream__class_level'):
        key = ('staff', ct.teacher_id)
        if key in seen:
            for t in tags:
                if t['staff'] and t['staff'].pk == ct.teacher_id:
                    t['reason'] += f', {ct.stream}'
            continue
        seen.add(key)
        tags.append({'user': ct.teacher.user, 'staff': ct.teacher, 'name': ct.teacher.full_name, 'phone': ct.teacher.phone,
                     'reason': f'Class teacher, {ct.stream}'})
    group_leads = []
    if getattr(n, 'club_id', None) and n.scope == 'CLUB':
        club = n.club
        group_leads = [(p_, f'Patron, {club.name}') for p_ in ([club.patron] if club.patron else []) + list(club.assistant_patrons.all())]
    if getattr(n, 'hostel_id', None) and n.scope == 'HOSTEL' and n.hostel.patron:
        group_leads = [(n.hostel.patron, f'Patron, {n.hostel.name}')]
    for staff_, why in group_leads:
        if ('staff', staff_.pk) not in seen:
            seen.add(('staff', staff_.pk))
            tags.append({'user': staff_.user, 'staff': staff_, 'name': staff_.full_name, 'phone': staff_.phone, 'reason': why})
    for m in SchoolMembership.objects.filter(school=school, is_active=True).select_related('user').prefetch_related('roles'):
        roles = [LEADER_ROLES[r.code] for r in m.roles.all() if r.code in LEADER_ROLES]
        if not roles:
            continue
        staff = StaffMember.objects.filter(user=m.user).first()
        if staff and ('staff', staff.pk) in seen:
            for t in tags:
                if t['staff'] and t['staff'].pk == staff.pk:
                    t['reason'] += ' · ' + ', '.join(roles)
            continue
        if ('user', m.user_id) in seen:
            continue
        seen.add(('user', m.user_id))
        if staff:
            seen.add(('staff', staff.pk))
        tags.append({'user': m.user, 'staff': staff, 'name': (staff.full_name if staff else m.user.get_full_name() or m.user.username),
                     'phone': staff.phone if staff else '', 'reason': ', '.join(roles)})
    return tags
