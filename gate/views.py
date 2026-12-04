"""Gate desk (scan in/out), today's gate register, absence alerts, settings and learner ID cards."""
import json
from io import BytesIO

from django import forms
from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.http import require_POST

from school.access_control import permission_required, request_has_permission
from school.models import ClassLevel, Student
from school.simple_page import page, style, badge, post_button
from .models import GateSettings, GateScan, AbsenceAlertRun
from . import services
from django.utils.html import escape

NAV = [('gate_desk', 'Scan desk'), ('gate_today', 'Gate register'), ('gate_cards_page', 'ID cards'), ('gate_settings', 'Settings')]


@permission_required('gate.manage')
def desk(request):
    school = request.current_school
    log = request.session.get('gate_log', [])
    mode = request.session.get('gate_mode', 'AUTO')
    if request.method == 'POST':
        if request.POST.get('mode') in ('AUTO', 'IN', 'OUT'):
            request.session['gate_mode'] = request.POST['mode']
            return redirect('gate_desk')
        code = request.POST.get('code', '')
        st = services.find_learner(code)
        if st is None:
            note, tone = f'"{code.strip()[:40]}" is not a learner admission number in this school.', 'error'
        else:
            _scan, note, tone = services.record_scan(st, school=school, user=request.user, direction=mode,
                                                     method='MANUAL' if request.POST.get('typed') else 'SCAN')
        log = ([{'t': timezone.localtime().strftime('%H:%M'), 'msg': note, 'tone': tone}] + log)[:20]
        request.session['gate_log'] = log
        return redirect('gate_desk')
    today = timezone.localdate()
    scans = GateScan.objects.filter(date=today)
    return render(request, 'gate/desk.html', {
        'log': log, 'mode': mode, 'arrived': scans.filter(direction='IN').values('student').distinct().count(),
        'left': scans.filter(direction='OUT').values('student').distinct().count(), 'late': scans.filter(late=True).count(),
        'sync_url': reverse('gate_sync'),
    })


@require_POST
@permission_required('gate.manage')
def sync(request):
    """Scans captured while the desk was offline: [{code, direction, at}] → recorded at their real time."""
    try:
        items = json.loads(request.body or b'[]')
        assert isinstance(items, list)
    except (ValueError, AssertionError):
        return JsonResponse({'error': 'Bad data'}, status=400)
    school, out = request.current_school, []
    now = timezone.now()
    for it in items[:500]:
        code = str((it or {}).get('code', ''))[:40]
        when = parse_datetime(str(it.get('at', ''))) or now
        if timezone.is_naive(when):
            when = timezone.make_aware(when)
        when = min(when, now)
        direction = it.get('direction') if it.get('direction') in ('AUTO', 'IN', 'OUT') else 'AUTO'
        st = services.find_learner(code)
        if st is None:
            out.append({'code': code, 'ok': False, 'msg': f'{code}: not found'})
            continue
        scan, note, tone = services.record_scan(st, school=school, user=request.user, direction=direction, method='OFFLINE', when=when)
        out.append({'code': code, 'ok': tone != 'error', 'msg': note})
    return JsonResponse({'results': out})


@permission_required('gate.view')
def today(request):
    day = parse_date(request.GET.get('date', '')) or timezone.localdate()
    can = request_has_permission(request, 'gate.manage')
    csrf = get_token(request)
    if request.method == 'POST' and can and request.POST.get('alerts'):
        run = services.send_absence_alerts(request.current_school, user=request.user, day=day)
        if run is None:
            messages.info(request, f'Absence alerts for {day:%d %b} were already sent.')
        else:
            messages.success(request, f'Absence alerts sent for {run.learners} learner(s) ({run.sms_sent} SMS).')
        return redirect(f"{reverse('gate_today')}?date={day}")
    scans = list(GateScan.objects.filter(date=day).select_related('student__class_level', 'student__stream', 'sms').order_by('-scanned_at')[:600])
    missing = services.not_arrived(day)
    arrived = len({s.student_id for s in scans if s.direction == 'IN'})
    run = AbsenceAlertRun.objects.filter(date=day).first()
    rows = [[timezone.localtime(s.scanned_at).strftime('%H:%M'), s.student.admission_number, s.student.full_name,
             f'{s.student.class_level} {s.student.stream.name if s.student.stream else ""}',
             badge('Arrived', 'ok') if s.direction == 'IN' else badge('Left', 'info'),
             badge('Late', 'warn') if s.late else '', s.get_method_display(),
             (s.sms.get_status_display() if s.sms else '—')] for s in scans]
    miss_rows = [[s.admission_number, s.full_name, f'{s.class_level} {s.stream.name if s.stream else ""}',
                  ', '.join(g.phone for g in s.guardians.all() if g.phone) or '—'] for s in missing]
    side = ''
    if can:
        if run:
            side = (f'<div class="es-card es-card-body mb-3"><div class="fw-semibold">Absence alerts</div><div class="small muted">Sent {run.get_trigger_display().lower()} '
                    f'on {timezone.localtime(run.created_at):%d %b %H:%M}: {run.learners} learner(s), {run.sms_sent} SMS.</div></div>')
        else:
            btn = post_button(f"{reverse('gate_today')}?date={day}", f'📩 SMS parents of {len(missing)} learner(s) not at school', csrf,
                              cls='btn btn-primary w-100', confirm='Send an absence SMS to the parents of every day scholar who has not arrived?',
                              fields={'alerts': '1'})
            side = (f'<div class="es-card es-card-body mb-3"><div class="fw-semibold mb-1">Absence alerts</div><div class="small muted mb-2">Day scholars with no gate '
                    f'arrival and no present / late / excused mark in the register. Boarders are left out. Sent once per day.</div>{btn}</div>')
    side += (f'<form method="get" class="es-card es-card-body"><label class="form-label small fw-semibold">Another day</label>'
             f'<input type="date" name="date" value="{day}" class="form-control mb-2"><button class="btn btn-soft btn-sm">Show</button></form>')
    late = sum(1 for s in scans if s.late)
    return page(request, kicker='Gate attendance', title=f'Gate register — {day:%A %d %b %Y}', nav=NAV, active='gate_today',
                kpis=[('Day scholars', services.day_scholar_count()), ('Arrived', arrived, '#15803d'), ('Late', late, '#b45309'),
                      ('Not arrived', len(missing), '#dc2626')],
                tables=[{'title': 'Not arrived', 'headers': ['Adm', 'Learner', 'Class', 'Parent phone'], 'rows': miss_rows,
                         'empty': 'Every day scholar has arrived or been marked.'},
                        {'title': 'Scans', 'headers': ['Time', 'Adm', 'Learner', 'Class', 'Direction', '', 'How', 'Parent SMS'], 'rows': rows,
                         'empty': 'No scans on this day.'}],
                side_html=side, actions=[(reverse('gate_desk'), 'Open scan desk', 'btn btn-primary btn-sm')] if can else None)


class SettingsForm(forms.ModelForm):
    class Meta:
        model = GateSettings
        fields = ['sms_on_arrival', 'sms_on_departure', 'late_after', 'mark_register', 'absence_alerts', 'min_scans_for_alerts',
                  'arrival_template', 'departure_template', 'absence_template']
        widgets = {'late_after': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
                   'arrival_template': forms.Textarea(attrs={'rows': 2}), 'departure_template': forms.Textarea(attrs={'rows': 2}),
                   'absence_template': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        style(self)

    def clean_min_scans_for_alerts(self):
        v = self.cleaned_data['min_scans_for_alerts']
        if v > 100:
            raise forms.ValidationError('Use a percentage from 0 to 100.')
        return v


@permission_required('gate.manage')
def settings_view(request):
    cfg = GateSettings.for_school(request.current_school.pk)
    form = SettingsForm(request.POST or None, instance=cfg)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Gate settings saved.')
        return redirect('gate_settings')
    runs = AbsenceAlertRun.objects.all()[:15]
    return page(request, kicker='Gate attendance', title='Gate settings', nav=NAV, active='gate_settings',
                intro='Messages can use {school}, {learner}, {name}, {adm}, {class}, {time} and {date}. Automatic absence alerts go out at 9:00 am on weekdays '
                      '(this needs the daily job on the paid plan); you can always send them from the gate register.',
                form=form, form_title='Gate and SMS settings',
                table={'title': 'Absence alert history', 'headers': ['Date', 'How', 'Learners', 'SMS', 'Note'],
                       'rows': [[f'{r.date:%a %d %b}', r.get_trigger_display(), r.learners, r.sms_sent, r.note] for r in runs],
                       'numeric': {2, 3}, 'empty': 'No absence alerts sent yet.'})


@permission_required('gate.view')
def cards_page(request):
    levels = ClassLevel.objects.order_by('name')
    opts = ''.join(f'<option value="{l.pk}">{escape(str(l))}</option>' for l in levels)
    extra = (f'<form method="get" action="{reverse("gate_cards")}" target="_blank" class="es-card es-card-body d-flex gap-2 flex-wrap align-items-end mb-3">'
             f'<div><label class="form-label small fw-semibold">Class</label><select name="class_level" class="form-select"><option value="">All classes</option>{opts}</select></div>'
             f'<div><label class="form-label small fw-semibold">Admission number (one learner)</label><input name="adm" class="form-control" placeholder="optional"></div>'
             '<button class="btn btn-primary">Print ID cards (PDF)</button></form>'
             '<div class="es-card es-card-body small">Each card has a QR code and a barcode of the admission number, so the same card works at the gate '
             'and at the library scan desk. Print on card stock (10 per A4 page, bank-card size) and laminate.</div>')
    return page(request, kicker='Gate attendance', title='Learner ID cards', nav=NAV, active='gate_cards_page', extra_html=extra)


def _cards_pdf(students, school):
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode import code128, qr
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle('Learner ID cards')
    W, H = A4
    cw, ch = 85.6 * mm, 54 * mm
    cols, rows = 2, 5
    mx = (W - cols * cw) / 3
    my = (H - rows * ch) / 6
    sname = (school.name if school else 'School')[:46]
    for i, s in enumerate(students):
        if i and i % (cols * rows) == 0:
            c.showPage()
        k = i % (cols * rows)
        x = mx + (k % cols) * (cw + mx)
        y = H - (k // cols + 1) * (ch + my)
        c.setStrokeColorRGB(.75, .78, .85)
        c.roundRect(x, y, cw, ch, 3 * mm, stroke=1, fill=0)
        c.setFillColorRGB(.11, .31, .85)
        c.roundRect(x, y + ch - 11 * mm, cw, 11 * mm, 3 * mm, stroke=0, fill=1)
        c.rect(x, y + ch - 11 * mm, cw, 4 * mm, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont('Helvetica-Bold', 8.5)
        c.drawString(x + 3 * mm, y + ch - 5.5 * mm, sname)
        c.setFont('Helvetica', 6.5)
        c.drawString(x + 3 * mm, y + ch - 9 * mm, 'LEARNER IDENTITY CARD')
        c.setFillColorRGB(0, 0, 0)
        text_x = x + 3 * mm
        if s.photo:
            try:
                with s.photo.open('rb') as fh:
                    c.drawImage(ImageReader(BytesIO(fh.read())), x + 3 * mm, y + 17 * mm, 20 * mm, 24 * mm, preserveAspectRatio=True, mask='auto')
                text_x = x + 25 * mm
            except Exception:
                pass
        c.setFont('Helvetica-Bold', 9)
        c.drawString(text_x, y + ch - 17 * mm, s.full_name[:28])
        c.setFont('Helvetica', 7.5)
        c.drawString(text_x, y + ch - 21.5 * mm, f'Adm. No: {s.admission_number}')
        c.drawString(text_x, y + ch - 25.5 * mm, f'Class: {s.class_level} {s.stream.name if s.stream else ""}'[:34])
        q = qr.QrCodeWidget(s.admission_number)
        b = q.getBounds()
        size = 22 * mm
        d = Drawing(size, size, transform=[size / (b[2] - b[0]), 0, 0, size / (b[3] - b[1]), 0, 0])
        d.add(q)
        renderPDF.draw(d, c, x + cw - size - 2 * mm, y + 15 * mm)
        bc = code128.Code128(s.admission_number, barHeight=8 * mm, barWidth=0.32 * mm, humanReadable=False)
        bc.drawOn(c, x + 3 * mm, y + 4 * mm)
        c.setFont('Helvetica', 5.5)
        c.drawString(x + 3 * mm, y + 13.5 * mm, 'If found, please return to the school.')
    if not students:
        c.drawString(40, H - 60, 'No learners matched.')
    c.save()
    return buf.getvalue()


@permission_required('gate.view')
def cards(request):
    qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'stream__name', 'last_name')
    if (request.GET.get('class_level') or '').isdigit():
        qs = qs.filter(class_level_id=request.GET['class_level'])
    if request.GET.get('adm'):
        qs = qs.filter(admission_number__iexact=request.GET['adm'].strip())
    r = HttpResponse(_cards_pdf(list(qs[:2000]), request.current_school), content_type='application/pdf')
    r['Content-Disposition'] = 'inline; filename="learner-id-cards.pdf"'
    return r
