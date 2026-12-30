"""Teacher registration by school leaders (principal, deputy, DOS, exam officer, school administrator).

A registered teacher gets a login, the Teacher role, a staff record, and free access to the resource library.
"""
import secrets

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import redirect, render

from django.db.models import Q

from .access_control import permission_required
from .usernames import clean_email_username, LABEL as USERNAME_LABEL
from .models import SchoolMembership, SchoolRole, StaffMember, AuditEvent

User = get_user_model()


class TeacherForm(forms.Form):
    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Mercy Atieno'}))
    username = forms.CharField(max_length=150, label=USERNAME_LABEL, widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'e.g. mercy@school.ac.ke'}))
    email = forms.EmailField(required=False, widget=forms.EmailInput(attrs={'class': 'form-control'}))
    phone = forms.CharField(max_length=30, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '07xx xxx xxx'}))
    staff_number = forms.CharField(label='TSC / staff number', max_length=40, widget=forms.TextInput(attrs={'class': 'form-control'}))
    department = forms.CharField(max_length=80, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Sciences'}))
    password = forms.CharField(label='Initial password', required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
                               help_text='Leave blank to generate one. Give it to the teacher; they can change it after logging in.')

    def clean_username(self):
        u = clean_email_username(self.cleaned_data['username'])
        if User.objects.filter(Q(username__iexact=u) | Q(email__iexact=u)).exists():
            raise ValidationError('That username is already taken.')
        return u

    def clean_password(self):
        p = self.cleaned_data.get('password') or ''
        if p:
            try:
                validate_password(p)
            except ValidationError as exc:
                raise ValidationError(list(exc.messages))
        return p


@permission_required('teachers.register')
def register_teacher(request):
    school = request.current_school
    form = TeacherForm(request.POST or None)
    created = None
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        if StaffMember.objects.filter(staff_number__iexact=cd['staff_number']).exists():
            form.add_error('staff_number', 'A staff member with this number already exists.')
        else:
            password = cd['password'] or f'Elimu-{secrets.token_hex(3)}'
            first, _, last = cd['full_name'].strip().partition(' ')
            with transaction.atomic():
                user = User.objects.create_user(cd['username'], email=cd['email'] or cd['username'], password=password, first_name=first[:150],
                                                last_name=last[:150], is_staff=True)
                membership = SchoolMembership.objects.create(school=school, user=user, is_active=True, invited_by=request.user)
                membership.roles.add(SchoolRole.objects.get(school=school, code='teacher'))
                StaffMember.objects.create(full_name=cd['full_name'].strip(), staff_number=cd['staff_number'].strip(), role='Teacher',
                                           department=cd['department'], phone=cd['phone'], email=user.email, user=user)
                AuditEvent.objects.create(user=request.user, action='CREATE', model_name='Teacher', object_reference=user.username,
                                          details=f'Teacher registered by {request.user.username}', ip_address=request.META.get('REMOTE_ADDR'))
            created = {'name': cd['full_name'], 'username': user.username, 'password': password}
            messages.success(request, f'{cd["full_name"]} registered. They can log in now and use the resource library free.')
            form = TeacherForm()
    teachers = (SchoolMembership.objects.filter(school=school, roles__code='teacher').select_related('user', 'invited_by')
                .order_by('-created_at').distinct()[:100])
    return render(request, 'school/register_teacher.html', {'form': form, 'created': created, 'teachers': teachers})
