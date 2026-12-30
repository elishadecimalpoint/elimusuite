import re

from django.http import HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from school.access_control import permission_required
from school.models import ClassLevel, Stream, Student
from school.simple_page import page
from . import idcards


@permission_required('gate.view')
def id_cards_page(request):
    year = timezone.localdate().year
    cl = ''.join(format_html('<option value="{}">{}</option>', c.pk, c.name) for c in ClassLevel.objects.order_by('name'))
    st = ''.join(format_html('<option value="{}">{} · {}</option>', s.pk, s.class_level.name, s.name) for s in Stream.objects.select_related('class_level').order_by('class_level__name', 'name'))
    form = format_html(
        '<form method="get" action="{}" target="_blank" class="es-card es-card-body row g-3 mb-3">'
        '<div class="col-md-4"><label class="form-label fw-semibold small">Class</label><select name="class_level" class="form-select"><option value="">All classes</option>{}</select></div>'
        '<div class="col-md-4"><label class="form-label fw-semibold small">Stream</label><select name="stream" class="form-select"><option value="">All streams</option>{}</select></div>'
        '<div class="col-md-4"><label class="form-label fw-semibold small">Valid until</label><input name="valid" class="form-control" value="Dec {}"></div>'
        '<div class="col-12"><label class="form-label fw-semibold small">Or only these learners (admission numbers, separated by commas or spaces)</label><input name="adm" class="form-control" placeholder="optional"></div>'
        '<div class="col-12 form-check ms-2"><input class="form-check-input" type="checkbox" name="back" value="1" id="bk" checked><label class="form-check-label" for="bk">Also print the back of each card (print double-sided, flip on the long edge)</label></div>'
        '<div class="col-12"><button class="btn btn-primary">Create ID cards (PDF)</button></div></form>'
        '<div class="es-card es-card-body small">Cards are bank-card size, ten to an A4 sheet. The QR code and the barcode both hold the admission number, so the same card works at the gate and the library desk. '
        'Add learner photos on each learner\'s record and the school logo in school details for the best result. Print on card stock and laminate.</div>', reverse('id_card_pdf'), mark_safe(cl), mark_safe(st), year)
    return page(request, kicker='People', title='Learner ID cards', intro='Print ID cards with a photo, QR code and barcode for a class, a stream or chosen learners.', extra_html=form)


@permission_required('gate.view')
def id_card_pdf(request):
    qs = Student.objects.filter(status='ACTIVE').select_related('class_level', 'stream').order_by('class_level__name', 'stream__name', 'last_name', 'first_name')
    g = request.GET
    if (g.get('class_level') or '').isdigit():
        qs = qs.filter(class_level_id=g['class_level'])
    if (g.get('stream') or '').isdigit():
        qs = qs.filter(stream_id=g['stream'])
    adms = [a for a in re.split(r'[,\s]+', g.get('adm', '').strip()) if a]
    if adms:
        qs = qs.filter(admission_number__in=adms[:500])
    data = idcards.build_pdf(list(qs[:1000]), request.current_school, valid_until=(g.get('valid') or '')[:20], both_sides=g.get('back') == '1')
    resp = HttpResponse(data, content_type='application/pdf')
    resp['Content-Disposition'] = 'inline; filename="learner-id-cards.pdf"'
    return resp
