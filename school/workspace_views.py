"""Workspace-wide helpers: learner/people search and the school details (letterhead) page."""
from django import forms
from django.contrib import messages
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse

from .access_control import permission_required, request_has_permission
from .models import Student, StaffMember, Guardian, SchoolProfile, AuditEvent


def people_search(request):
    if not request.user.is_authenticated:
        return JsonResponse({'results': []}, status=401)
    q = (request.GET.get('q') or '').strip()
    results = []
    if len(q) < 2:
        return JsonResponse({'results': results})
    if request_has_permission(request, 'students.view'):
        for s in Student.objects.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(middle_name__icontains=q)
                                        | Q(admission_number__icontains=q)).select_related('class_level', 'stream')[:8]:
            results.append({'title': s.full_name, 'subtitle': f'Learner · {s.admission_number} · {s.stream or s.class_level}',
                            'url': reverse('student_detail', args=[s.pk])})
    if request_has_permission(request, 'guardians.view'):
        for g in Guardian.objects.filter(Q(full_name__icontains=q) | Q(phone__icontains=q))[:5]:
            results.append({'title': g.full_name, 'subtitle': f'Guardian · {g.phone}', 'url': reverse('guardian_detail', args=[g.pk])})
    if request_has_permission(request, 'staff.view'):
        for m in StaffMember.objects.filter(Q(full_name__icontains=q) | Q(staff_number__icontains=q))[:5]:
            results.append({'title': m.full_name, 'subtitle': f'Staff · {m.staff_number} · {m.role}', 'url': reverse('staff_list') + f'?q={m.staff_number}'})
    return JsonResponse({'results': results})


class SchoolDetailsForm(forms.ModelForm):
    class Meta:
        model = SchoolProfile
        fields = ['name', 'registered_name', 'ownership', 'moe_registration_number', 'knec_code', 'kra_pin', 'motto', 'logo', 'phone', 'email', 'address', 'county', 'head_teacher_name', 'currency',
                  'offers_early', 'offers_primary', 'offers_junior', 'offers_senior', 'offers_tertiary', 'tertiary_type', 'tertiary_type_other', 'tertiary_semesters']
        widgets = {'address': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for f in self.fields.values():
            if isinstance(f.widget, forms.CheckboxInput):
                f.widget.attrs.setdefault('class', 'form-check-input')
            elif isinstance(f.widget, forms.Select):
                f.widget.attrs.setdefault('class', 'form-select')
            else:
                f.widget.attrs.setdefault('class', 'form-control')

    def clean(self):
        data = super().clean()
        if not any(data.get(k) for k in ('offers_early', 'offers_primary', 'offers_junior', 'offers_senior', 'offers_tertiary')):
            raise forms.ValidationError('The school must offer at least one level: pre-primary, primary, junior, senior or tertiary.')
        if data.get('offers_tertiary'):
            if not data.get('tertiary_type'):
                self.add_error('tertiary_type', 'Say what kind of tertiary institution this is.')
            elif data.get('tertiary_type') == 'OTHER' and not (data.get('tertiary_type_other') or '').strip():
                self.add_error('tertiary_type_other', 'Please say what kind of institution it is.')
        else:
            data['tertiary_type'], data['tertiary_type_other'] = '', ''
        return data

    def clean_kra_pin(self):
        from .access_forms import clean_kra_pin
        return clean_kra_pin(self.cleaned_data.get('kra_pin'))

    def clean_logo(self):
        logo = self.cleaned_data.get('logo')
        if logo and getattr(logo, 'size', 0) > 2 * 1024 * 1024:
            raise forms.ValidationError('Logo must be 2 MB or smaller.')
        return logo


@permission_required('school.settings')
def school_details(request):
    school = request.current_school
    form = SchoolDetailsForm(request.POST or None, request.FILES or None, instance=school)
    if request.method == 'POST' and form.is_valid():
        form.save()
        AuditEvent.objects.create(user=request.user, action='Updated school details', model_name='SchoolProfile',
                                  object_reference=str(school.pk), ip_address=request.META.get('REMOTE_ADDR'))
        messages.success(request, 'School details saved. They now appear on report cards and receipts.')
        return redirect('school_details')
    return render(request, 'school/school_details.html', {'form': form})


def media_file(request, path):
    """Serve uploaded files safely in production.

    * school_logos/ — public (letterheads, public forms)
    * student_photos/ — staff who can view learners, or the learner and their own parents
    * everything else (class work, admissions, leave) — only through their own permission-checked views
    """
    import mimetypes
    import os
    from django.http import FileResponse, Http404
    from django.core.files.storage import default_storage
    path = os.path.normpath(path).lstrip('/')
    if path.startswith('..') or '/../' in path:
        raise Http404
    top = path.split('/', 1)[0]
    if top == 'school_logos':
        pass
    elif top == 'student_photos':
        # Staff who may view learner records, or the learner's own family; other parents cannot browse photos.
        from .access_control import request_has_permission
        student = Student.objects.filter(photo=path).first() if request.user.is_authenticated else None
        if not student:
            raise Http404
        own = student.user_id == request.user.pk or student.guardians.filter(user=request.user).exists()
        if not own and not request_has_permission(request, 'students.view'):
            raise Http404
    else:
        raise Http404
    if not default_storage.exists(path):
        raise Http404
    response = FileResponse(default_storage.open(path, 'rb'), content_type=mimetypes.guess_type(path)[0] or 'application/octet-stream')
    response['Cache-Control'] = 'public, max-age=86400' if top == 'school_logos' else 'private, max-age=300'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def web_manifest(request):
    from django.http import JsonResponse
    name = request.current_school.name if getattr(request, 'current_school', None) else 'ElimuSuite'
    return JsonResponse({
        'name': f'ElimuSuite – {name}' if name != 'ElimuSuite' else 'ElimuSuite', 'short_name': 'ElimuSuite',
        'description': 'School management: report cards, exams, fees and M-Pesa.',
        'start_url': '/?source=pwa', 'scope': '/', 'display': 'standalone', 'orientation': 'portrait',
        'background_color': '#f6f7f9', 'theme_color': '#10b981',
        'icons': [{'src': '/static/school/icons/icon-192.png', 'sizes': '192x192', 'type': 'image/png'},
                  {'src': '/static/school/icons/icon-512.png', 'sizes': '512x512', 'type': 'image/png'},
                  {'src': '/static/school/icons/maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'}],
    }, content_type='application/manifest+json')


def service_worker(request):
    from django.conf import settings
    from django.http import HttpResponse
    from django.contrib.staticfiles import finders
    path = finders.find('school/sw.js') or str(settings.STATIC_ROOT / 'school' / 'sw.js')
    with open(path, 'rb') as f:
        resp = HttpResponse(f.read(), content_type='application/javascript')
    resp['Service-Worker-Allowed'] = '/'
    resp['Cache-Control'] = 'no-cache'
    return resp


def assetlinks(request):
    """Digital Asset Links so the Android app can open ElimuSuite links directly (set ANDROID_CERT_SHA256)."""
    import os
    from django.http import JsonResponse
    fingerprints = [x.strip() for x in os.environ.get('ANDROID_CERT_SHA256', '').split(',') if x.strip()]
    data = [{'relation': ['delegate_permission/common.handle_all_urls'],
             'target': {'namespace': 'android_app', 'package_name': os.environ.get('ANDROID_PACKAGE', 'ke.elimusuite.app'),
                        'sha256_cert_fingerprints': fingerprints}}] if fingerprints else []
    return JsonResponse(data, safe=False)
