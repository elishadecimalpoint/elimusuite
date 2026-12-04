"""Boarding & hostels: hostels, rooms, bed allocation, boarders list, boarding fee billing and exeat passes."""
import secrets
from io import BytesIO

from django import forms
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from school.access_control import permission_required, request_has_permission
from school.models import Student, StaffMember, FeeItem, FeeCharge, AuditEvent
from school.portal_services import send_sms
from school.simple_page import page, style, badge, link, button, post_button, money, DateInput, DateTimeInput
from .models import Hostel, Room, Allocation, Exeat
from django.utils.safestring import mark_safe

NAV = [('boarding_home', 'Hostels'), ('boarding_allocations', 'Boarders & beds'), ('boarding_exeats', 'Exeats & leave-outs')]


def _students():
    return Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'last_name', 'first_name')


class HostelForm(forms.ModelForm):
    class Meta:
        model = Hostel
        fields = ['name', 'gender', 'patron', 'term_fee', 'notes', 'active']

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['patron'].queryset = StaffMember.objects.filter(active=True).order_by('full_name')
        style(self)


class RoomForm(forms.Form):
    names = forms.CharField(label='Room / cubicle names', help_text='One room, or several separated by commas, e.g. "A1, A2, A3" or a range "1-12".')
    beds = forms.IntegerField(label='Beds in each room', min_value=1, max_value=200, initial=8)


class AllocationForm(forms.ModelForm):
    class Meta:
        model = Allocation
        fields = ['student', 'hostel', 'room', 'bed', 'start_date', 'notes']
        widgets = {'start_date': DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields['student'].queryset = _students()
        self.fields['hostel'].queryset = Hostel.objects.filter(active=True)
        self.fields['room'].queryset = Room.objects.select_related('hostel')
        self.fields['room'].required = False
        style(self)

    def clean(self):
        c = super().clean()
        room, hostel, bed = c.get('room'), c.get('hostel'), (c.get('bed') or '').strip()
        if room and hostel and room.hostel_id != hostel.pk:
            self.add_error('room', f'{room.name} is not in {hostel.name}.')
        if room:
            taken = Allocation.objects.filter(room=room, active=True).exclude(student=c.get('student'))
            if taken.count() >= room.beds:
                self.add_error('room', f'{room} is full ({room.beds} beds).')
            if bed and taken.filter(bed__iexact=bed).exists():
                self.add_error('bed', f'Bed {bed} in {room} is already allocated.')
        s, h = c.get('student'), hostel
        if s and h and h.gender in ('M', 'F') and s.gender in ('M', 'F') and s.gender != h.gender:
            self.add_error('hostel', f'{h.name} is a {h.get_gender_display().lower()} hostel.')
        return c


class ExeatForm(forms.ModelForm):
    class Meta:
        model = Exeat
        fields = ['student', 'kind', 'reason', 'leave_at', 'return_by', 'picked_by', 'picked_by_phone']
        widgets = {'leave_at': DateTimeInput(), 'return_by': DateTimeInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        boarders = Allocation.objects.filter(active=True).values_list('student_id', flat=True)
        self.fields['student'].queryset = _students().filter(pk__in=boarders) or _students()
        style(self)

    def clean(self):
        c = super().clean()
        if c.get('leave_at') and c.get('return_by') and c['return_by'] <= c['leave_at']:
            self.add_error('return_by', 'The return time must be after the leaving time.')
        return c


def _occupied(hostel_id=None, room_id=None):
    qs = Allocation.objects.filter(active=True)
    if hostel_id:
        qs = qs.filter(hostel_id=hostel_id)
    if room_id:
        qs = qs.filter(room_id=room_id)
    return qs.count()


@permission_required('boarding.view')
def home(request):
    can = request_has_permission(request, 'boarding.manage')
    edit = Hostel.objects.filter(pk=request.GET.get('edit') or 0).first()
    form = HostelForm(request.POST or None, instance=edit) if can else None
    if request.method == 'POST' and can and form.is_valid():
        h = form.save()
        messages.success(request, f'{h.name} saved. Add its rooms next.')
        return redirect('boarding_hostel', pk=h.pk)
    hostels = Hostel.objects.select_related('patron').prefetch_related('rooms').annotate(n=Count('allocations', filter=Q(allocations__active=True)))
    rows, cap_total, occ_total = [], 0, 0
    for h in hostels:
        cap = h.capacity
        cap_total += cap
        occ_total += h.n
        free = cap - h.n
        rows.append([link(reverse('boarding_hostel', args=[h.pk]), h.name, 'fw-semibold'), h.get_gender_display(), h.patron.full_name if h.patron else '—',
                     h.rooms.count(), cap, h.n, badge(free, 'ok' if free > 0 else 'bad'), money(h.term_fee) if h.term_fee else '—',
                     (button(f'?edit={h.pk}', 'Edit') if can else '') if h.active else badge('Not in use')])
    now = timezone.now()
    out = Exeat.objects.filter(status='OUT')
    kpis = [('Hostels', hostels.count()), ('Bed capacity', cap_total), ('Boarders', occ_total), ('Free beds', max(cap_total - occ_total, 0)),
            ('Out on exeat', out.count()), ('Overdue returns', out.filter(return_by__lt=now).count(), '#dc2626' if out.filter(return_by__lt=now).exists() else None)]
    return page(request, kicker='Boarding', title='Hostels & dormitories', intro=mark_safe('Hostels, rooms and beds. Open a hostel to add rooms; allocate learners to beds under <b>Boarders &amp; beds</b>.'),
                nav=NAV, active='boarding_home', kpis=kpis,
                table={'headers': ['Hostel', 'For', 'Patron', 'Rooms', 'Beds', 'Boarders', 'Free', 'Fee / term', ''], 'rows': rows, 'numeric': {3, 4, 5, 6, 7},
                       'empty': 'No hostels yet. Add the first one.'},
                form=form, form_title=f'Edit {edit.name}' if edit else 'Add a hostel', form_submit='Save hostel')


@permission_required('boarding.view')
def hostel(request, pk):
    h = get_object_or_404(Hostel, pk=pk)
    can = request_has_permission(request, 'boarding.manage')
    form = RoomForm(request.POST or None) if can else None
    if form:
        style(form)
    if request.method == 'POST' and can:
        if request.POST.get('delete_room'):
            r = get_object_or_404(Room, pk=request.POST['delete_room'], hostel=h)
            if r.allocations.filter(active=True).exists():
                messages.error(request, f'{r.name} still has boarders. Move them first.')
            else:
                r.delete()
                messages.success(request, 'Room removed.')
            return redirect('boarding_hostel', pk=h.pk)
        if form.is_valid():
            names = []
            for part in form.cleaned_data['names'].split(','):
                part = part.strip()
                if '-' in part and all(x.strip().isdigit() for x in part.split('-', 1)):
                    a, b = (int(x) for x in part.split('-', 1))
                    names += [str(i) for i in range(min(a, b), max(a, b) + 1)][:200]
                elif part:
                    names.append(part[:40])
            made = 0
            for n in names:
                _, created = Room.objects.get_or_create(hostel=h, name=n, defaults={'beds': form.cleaned_data['beds']})
                made += created
            messages.success(request, f'{made} room(s) added to {h.name}.')
            return redirect('boarding_hostel', pk=h.pk)
    csrf = get_token(request)
    rooms = h.rooms.annotate(n=Count('allocations', filter=Q(allocations__active=True)))
    rows = [[r.name, r.beds, r.n, badge(r.beds - r.n, 'ok' if r.beds > r.n else 'bad'),
             ', '.join(a.student.full_name.split()[0] + (f' (bed {a.bed})' if a.bed else '') for a in r.allocations.filter(active=True).select_related('student')) or '—',
             post_button('', 'Remove', csrf, 'btn btn-link btn-sm text-danger', 'Remove this room?', {'delete_room': r.pk}) if can and not r.n else '']
            for r in rooms]
    unroomed = Allocation.objects.filter(hostel=h, active=True, room__isnull=True).select_related('student', 'student__class_level')
    t2 = {'title': 'Boarders without a room', 'headers': ['Learner', 'Adm', 'Class'], 'rows': [[a.student.full_name, a.student.admission_number, a.student.class_level] for a in unroomed],
          'empty': 'Everyone in this hostel has a room.'}
    return page(request, kicker='Boarding', title=h.name, intro=f'{h.get_gender_display()} hostel · patron {h.patron.full_name if h.patron else "not set"} · {h.capacity} beds, {_occupied(h.pk)} boarders.',
                nav=NAV, active='boarding_home', actions=[(reverse('boarding_allocations') + f'?hostel={h.pk}', 'Boarders list'), (reverse('boarding_home') + f'?edit={h.pk}', 'Edit hostel')],
                tables=[{'title': 'Rooms', 'headers': ['Room', 'Beds', 'Occupied', 'Free', 'Boarders', ''], 'rows': rows, 'numeric': {1, 2, 3}, 'empty': 'No rooms yet.'}, t2],
                form=form, form_title='Add rooms', form_submit='Add rooms')


@permission_required('boarding.view')
def allocations(request):
    can = request_has_permission(request, 'boarding.manage')
    qs = Allocation.objects.filter(active=True).select_related('student', 'student__class_level', 'student__stream', 'hostel', 'room')
    hostel_id = request.GET.get('hostel') or ''
    if hostel_id.isdigit():
        qs = qs.filter(hostel_id=hostel_id)
    q = (request.GET.get('q') or '').strip()
    if q:
        qs = qs.filter(Q(student__first_name__icontains=q) | Q(student__last_name__icontains=q) | Q(student__admission_number__icontains=q))
    if request.GET.get('export') == 'xlsx':
        return _export(qs)
    form = AllocationForm(request.POST or None, initial={'hostel': hostel_id or None}) if can else None
    if request.method == 'POST' and can:
        if request.POST.get('end'):
            a = get_object_or_404(Allocation, pk=request.POST['end'], active=True)
            a.active, a.end_date = False, timezone.localdate()
            a.save()
            messages.success(request, f'{a.student.full_name} checked out of {a.hostel.name}.')
            return redirect(request.get_full_path())
        if request.POST.get('bill'):
            n, total = _bill_boarding(request)
            messages.success(request, f'Boarding fee billed to {n} boarder(s), KES {total:,.2f} in total.' if n else 'Nothing to bill: every boarder is already billed for this term, or the hostels have no fee set.')
            return redirect('boarding_allocations')
        if form.is_valid():
            with transaction.atomic():
                Allocation.objects.filter(student=form.cleaned_data['student'], active=True).update(active=False, end_date=timezone.localdate())
                a = form.save()
            messages.success(request, f'{a.student.full_name} allocated to {a.hostel.name}' + (f', {a.room.name}' if a.room else '') + (f', bed {a.bed}' if a.bed else '') + '.')
            return redirect(request.get_full_path())
    csrf = get_token(request)
    rows = [[link(reverse('student_detail', args=[a.student_id]), a.student.full_name), a.student.admission_number, f'{a.student.class_level} {a.student.stream or ""}',
             a.hostel.name, a.room.name if a.room else '—', a.bed or '—', a.start_date.strftime('%d %b %Y'),
             post_button('', 'Check out', csrf, 'btn btn-link btn-sm text-danger', f'Check {a.student.first_name} out of the hostel?', {'end': a.pk}) if can else '']
            for a in qs]
    hostels = Hostel.objects.filter(active=True)
    filt = '<form class="es-card es-card-body d-flex gap-2 flex-wrap mb-3 no-print" method="get"><select name="hostel" class="form-select form-select-sm" style="max-width:220px"><option value="">All hostels</option>' + ''.join(
        f'<option value="{h.pk}" {"selected" if str(h.pk) == hostel_id else ""}>{escape(h.name)}</option>' for h in hostels) + \
        f'</select><input name="q" value="{escape(q)}" class="form-control form-control-sm" style="max-width:220px" placeholder="Search learner"><button class="btn btn-sm btn-soft">Filter</button></form>'
    side = ''
    if can:
        side = (f'<form method="post" class="es-card es-card-body"><input type="hidden" name="csrfmiddlewaretoken" value="{csrf}"><input type="hidden" name="bill" value="1">'
                '<h2 class="h6">Bill boarding fee</h2><p class="small muted">Adds each hostel\'s fee per term to every boarder\'s fee account for the current term. Boarders already billed are skipped.</p>'
                '<button class="btn btn-soft btn-sm">Bill this term</button></form>')
    return page(request, kicker='Boarding', title='Boarders & beds', intro=f'{qs.count()} boarder(s) shown.', nav=NAV, active='boarding_allocations',
                actions=[(request.path + '?export=xlsx' + (f'&hostel={hostel_id}' if hostel_id else ''), 'Export boarders list (Excel)')], extra_html=filt,
                table={'headers': ['Learner', 'Adm', 'Class', 'Hostel', 'Room', 'Bed', 'Since', ''], 'rows': rows, 'empty': 'No boarders allocated yet.'},
                form=form, form_title='Allocate a bed', form_submit='Allocate', form_note='Allocating a learner who already has a bed moves them.', side_html=side)


def _bill_boarding(request):
    from transport.services import current_term
    term = current_term()
    if not term:
        return 0, 0
    item = FeeItem.objects.get_or_create(name='Boarding', defaults={'description': 'Boarding / hostel fee'})[0]
    n, total = 0, 0
    for a in Allocation.objects.filter(active=True, hostel__term_fee__gt=0).select_related('hostel', 'student'):
        if FeeCharge.objects.filter(student=a.student, term=term, fee_item=item).exists():
            continue
        FeeCharge.objects.create(student=a.student, academic_year=term.academic_year, term=term, fee_item=item, amount=a.hostel.term_fee,
                                 due_date=term.start_date, notes=f'Boarding — {a.hostel.name}')
        n += 1
        total += a.hostel.term_fee
    if n:
        AuditEvent.objects.create(user=request.user, action='BILL_BOARDING', model_name='FeeCharge', object_reference=str(term), details=f'{n} boarders, KES {total}')
    return n, total


def _export(qs):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Boarders'
    ws.append(['Admission', 'Learner', 'Gender', 'Class', 'Stream', 'Hostel', 'Room', 'Bed', 'Since', 'Guardian phone'])
    for c in ws[1]:
        c.font = Font(bold=True)
    for a in qs:
        g = a.student.guardians.exclude(phone='').first()
        ws.append([a.student.admission_number, a.student.full_name, a.student.get_gender_display(), str(a.student.class_level), str(a.student.stream or ''),
                   a.hostel.name, a.room.name if a.room else '', a.bed, a.start_date, g.phone if g else ''])
    for col, w in zip('ABCDEFGHIJ', (14, 28, 8, 12, 10, 18, 10, 6, 12, 16)):
        ws.column_dimensions[col].width = w
    buf = BytesIO()
    wb.save(buf)
    r = HttpResponse(buf.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    r['Content-Disposition'] = 'attachment; filename="boarders.xlsx"'
    return r


def _notify_parent(request, ex, text):
    g = ex.student.guardians.exclude(phone='').first()
    if g:
        send_sms(recipient=g.phone.strip(), message=text[:480], user=request.user)


@permission_required('boarding.view')
def exeats(request):
    can = request_has_permission(request, 'boarding.manage')
    status = request.GET.get('status', 'open')
    form = ExeatForm(request.POST or None) if can else None
    school = getattr(request, 'current_school', None)
    sname = school.name if school else 'School'
    if request.method == 'POST' and can:
        act = request.POST.get('act')
        if act:
            ex = get_object_or_404(Exeat, pk=request.POST.get('pk'))
            now = timezone.now()
            if act == 'approve' and ex.status == 'REQUESTED':
                ex.status, ex.approved_by, ex.gate_code = 'APPROVED', request.user, secrets.token_hex(3).upper()
            elif act == 'reject' and ex.status in ('REQUESTED', 'APPROVED'):
                ex.status = 'REJECTED'
            elif act == 'out' and ex.status == 'APPROVED':
                ex.status, ex.out_at = 'OUT', now
                _notify_parent(request, ex, f'{sname}: {ex.student.first_name} has left school ({ex.get_kind_display()}) at {timezone.localtime(now):%d %b %H:%M}'
                                            f'{" with " + ex.picked_by if ex.picked_by else ""}. Expected back by {timezone.localtime(ex.return_by):%a %d %b %H:%M}.')
            elif act == 'returned' and ex.status == 'OUT':
                ex.status, ex.returned_at = 'RETURNED', now
                _notify_parent(request, ex, f'{sname}: {ex.student.first_name} reported back to school at {timezone.localtime(now):%d %b %H:%M}. Thank you.')
            else:
                messages.error(request, 'That action is not possible for this pass.')
                return redirect(request.get_full_path())
            ex.save()
            messages.success(request, f'{ex.student.full_name}: {ex.get_status_display()}.')
            return redirect(request.get_full_path())
        if form.is_valid():
            ex = form.save()
            messages.success(request, f'Exeat request for {ex.student.full_name} recorded. Approve it to issue the gate pass.')
            return redirect('boarding_exeats')
    qs = Exeat.objects.select_related('student', 'student__class_level', 'approved_by')
    if status == 'open':
        qs = qs.filter(status__in=['REQUESTED', 'APPROVED', 'OUT'])
    elif status == 'overdue':
        qs = qs.filter(status='OUT', return_by__lt=timezone.now())
    elif status in dict(Exeat.STATUS):
        qs = qs.filter(status=status)
    csrf = get_token(request)
    tone = {'REQUESTED': 'info', 'APPROVED': 'ok', 'OUT': 'warn', 'RETURNED': 'muted', 'REJECTED': 'bad'}
    rows = []
    for ex in qs[:300]:
        acts = []
        if can:
            if ex.status == 'REQUESTED':
                acts += [post_button('', 'Approve', csrf, 'btn btn-primary btn-sm', '', {'act': 'approve', 'pk': ex.pk}),
                         post_button('', 'Reject', csrf, 'btn btn-link btn-sm text-danger', '', {'act': 'reject', 'pk': ex.pk})]
            elif ex.status == 'APPROVED':
                acts += [button(reverse('boarding_gate_pass', args=[ex.pk]), 'Gate pass'), post_button('', 'Mark out', csrf, 'btn btn-soft btn-sm', '', {'act': 'out', 'pk': ex.pk})]
            elif ex.status == 'OUT':
                acts.append(post_button('', 'Mark returned', csrf, 'btn btn-primary btn-sm', '', {'act': 'returned', 'pk': ex.pk}))
        st = badge('Overdue', 'bad') if ex.overdue else (badge('Returned late', 'warn') if ex.returned_late else badge(ex.get_status_display(), tone[ex.status]))
        rows.append([ex.student.full_name, str(ex.student.class_level), ex.get_kind_display(), ex.reason, timezone.localtime(ex.leave_at).strftime('%d %b %H:%M'),
                     timezone.localtime(ex.return_by).strftime('%d %b %H:%M'), ex.picked_by or '—', st, ' '.join(acts)])
    filt = '<nav class="an-tabs" style="border:0;margin-bottom:8px">' + ''.join(
        f'<a class="{"on" if status == k else ""}" href="?status={k}">{v}</a>' for k, v in [('open', 'Open'), ('overdue', 'Overdue'), ('RETURNED', 'Returned'), ('REJECTED', 'Rejected'), ('all', 'All')]) + '</nav>'
    return page(request, kicker='Boarding', title='Exeats & leave-outs', intro='Request → approve (gate pass with a code) → mark out → mark returned. Parents get an SMS when the learner leaves and when they report back.',
                nav=NAV, active='boarding_exeats', extra_html=filt,
                table={'headers': ['Learner', 'Class', 'Type', 'Reason', 'Leaves', 'Back by', 'Picked by', 'Status', ''], 'rows': rows, 'empty': 'No passes here.'},
                form=form, form_title='New exeat / leave-out', form_submit='Record request')


@permission_required('boarding.view')
def gate_pass(request, pk):
    from reportlab.lib.pagesizes import A6
    from reportlab.pdfgen import canvas
    ex = get_object_or_404(Exeat.objects.select_related('student', 'student__class_level', 'approved_by'), pk=pk, status__in=['APPROVED', 'OUT', 'RETURNED'])
    school = getattr(request, 'current_school', None)
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A6)
    w, h = A6
    y = h - 28
    c.setFont('Helvetica-Bold', 12)
    c.drawCentredString(w / 2, y, (school.name if school else 'School')[:40])
    y -= 16
    c.setFont('Helvetica-Bold', 10)
    c.drawCentredString(w / 2, y, 'EXEAT / GATE PASS')
    y -= 22
    c.setFont('Helvetica', 9)
    a = Allocation.objects.filter(student=ex.student, active=True).select_related('hostel').first()
    for label, val in [('Learner', ex.student.full_name), ('Adm no.', ex.student.admission_number), ('Class', str(ex.student.class_level)),
                       ('Hostel', a.hostel.name if a else '—'), ('Type', ex.get_kind_display()), ('Reason', ex.reason[:48]),
                       ('Leaves', timezone.localtime(ex.leave_at).strftime('%a %d %b %Y %H:%M')), ('Back by', timezone.localtime(ex.return_by).strftime('%a %d %b %Y %H:%M')),
                       ('Picked by', f'{ex.picked_by} {ex.picked_by_phone}'.strip() or '—'), ('Approved by', ex.approved_by.get_full_name() or ex.approved_by.username if ex.approved_by else '—')]:
        c.setFont('Helvetica-Bold', 8.5)
        c.drawString(18, y, label)
        c.setFont('Helvetica', 8.5)
        c.drawString(80, y, str(val)[:52])
        y -= 13
    y -= 8
    c.setFont('Helvetica-Bold', 16)
    c.drawCentredString(w / 2, y, f'Gate code: {ex.gate_code or "—"}')
    y -= 30
    c.setFont('Helvetica', 8)
    c.drawString(18, y, 'Gate: time out ________   time in ________   sign ________')
    c.showPage()
    c.save()
    r = HttpResponse(buf.getvalue(), content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="gate-pass-{ex.pk}.pdf"'
    return r
