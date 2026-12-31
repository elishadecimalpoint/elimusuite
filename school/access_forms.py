from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Q
from .usernames import clean_email_username, LABEL as USERNAME_LABEL
from .models import SchoolProfile, SchoolRole, SchoolMembership, Student, Guardian
from .access_control import PERMISSIONS, SENSITIVE_GRANTS
from .cbc import CATEGORY_CHOICES

User = get_user_model()


class CategoriesMixin:
    """School categories (Pre-primary / Primary / Junior / Senior / Tertiary): choose any."""

    def clean_categories(self):
        cats = self.cleaned_data.get('categories') or []
        if not cats and self.data.get('school_type'):
            cats = ['SENIOR'] if self.data.get('school_type') == 'SENIOR' else ['EARLY', 'PRIMARY', 'JUNIOR']
        if not cats:
            raise ValidationError('Choose at least one level: pre-primary, primary, junior, senior or tertiary.')
        return cats

    def clean(self):
        data = super().clean()
        if 'TERTIARY' in (data.get('categories') or []):
            if not data.get('tertiary_type'):
                self.add_error('tertiary_type', 'Say what kind of tertiary institution this is.')
            elif data.get('tertiary_type') == 'OTHER' and not (data.get('tertiary_type_other') or '').strip():
                self.add_error('tertiary_type_other', 'Please say what kind of institution it is.')
        return data


class TertiaryFieldsMixin(forms.Form):
    tertiary_type = forms.ChoiceField(choices=[('', 'Choose…')] + SchoolProfile.TERTIARY_TYPES, required=False, label='Type of tertiary institution')
    tertiary_type_other = forms.CharField(max_length=80, required=False, label='If other, please say')
    tertiary_semesters = forms.TypedChoiceField(choices=[(2, 'Two semesters a year'), (3, 'Three semesters a year')], coerce=int, initial=2, required=False, label='Semesters in a year')


def category_flags(cats):
    return {'offers_early': 'EARLY' in cats, 'offers_primary': 'PRIMARY' in cats, 'offers_junior': 'JUNIOR' in cats, 'offers_senior': 'SENIOR' in cats,
            'offers_tertiary': 'TERTIARY' in cats}


def tertiary_settings(cd):
    if 'TERTIARY' not in (cd.get('categories') or []):
        return {}
    return {'tertiary_type': cd.get('tertiary_type') or '', 'tertiary_type_other': (cd.get('tertiary_type_other') or '').strip() if cd.get('tertiary_type') == 'OTHER' else '',
            'tertiary_semesters': cd.get('tertiary_semesters') or 2}





ADMIN_ROLE = 'school-admin'
PLATFORM_ONLY_ROLES = {'school-super-admin'}


def actor_is_school_admin(actor, school):
    """A School Administrator of this school may give the School Administrator role to another account in the same
    school (e.g. the principal's office account and personal account). Platform-only roles stay with the owner."""
    if actor.is_superuser:
        return True
    return SchoolMembership.objects.filter(school=school, user=actor, is_active=True, roles__code=ADMIN_ROLE).exists()


def active_admins(school, exclude_membership=None):
    qs = SchoolMembership.objects.filter(school=school, is_active=True, user__is_active=True, roles__code=ADMIN_ROLE)
    if exclude_membership is not None:
        qs = qs.exclude(pk=exclude_membership.pk)
    return qs.distinct()


def clean_phone(value):
    value = (value or '').strip()
    if value and len([c for c in value if c.isdigit()]) < 9:
        raise ValidationError('Enter a full phone number, e.g. 0712 345 678.')
    return value


import re as _re


def clean_kra_pin(value):
    value = (value or '').strip().upper().replace(' ', '')
    if value and not _re.fullmatch(r'[AP]\d{7,9}[A-Z]', value):
        raise ValidationError('Enter a valid KRA PIN: a letter A or P, the digits, then a letter (e.g. P051234567Z).')
    return value


SIGN_IN_PHONE_HELP = ("Receives the SMS code for two-step sign-in. Needed for office accounts (e.g. principal@school) that are "
                      "not linked to a staff record. Leave blank to use the staff record's phone.")

ALLOWED_EMAIL_ENDINGS = ('@gmail.com', '@yahoo.com', '@outlook.com', '@ac.ke', '.ac.ke', '@sc.ke', '.sc.ke')


def check_email_ending(value):
    if not value.lower().endswith(ALLOWED_EMAIL_ENDINGS):
        raise ValidationError('Use an email ending in @gmail.com, @yahoo.com, @outlook.com, .ac.ke or .sc.ke.')


class SchoolRegistrationForm(CategoriesMixin, TertiaryFieldsMixin):
    field_order = ['school_name', 'registered_name', 'ownership', 'moe_registration_number', 'knec_code', 'kra_pin', 'categories', 'tertiary_type', 'tertiary_type_other', 'tertiary_semesters']
    school_name = forms.CharField(max_length=180, label='School name')
    categories = forms.MultipleChoiceField(choices=CATEGORY_CHOICES, widget=forms.CheckboxSelectMultiple, required=False,
                                           label='Levels the school offers', initial=['EARLY', 'PRIMARY', 'JUNIOR'], help_text='Tick every level you teach.')
    registered_name = forms.CharField(max_length=180, required=False, label='Registered name', help_text='As on the registration certificate, if it differs from the school name.')
    ownership = forms.ChoiceField(choices=SchoolProfile.OWNERSHIP_CHOICES, widget=forms.RadioSelect, initial='PRIVATE', label='The school is')
    moe_registration_number = forms.CharField(max_length=40, required=False, label='MoE registration number (optional)')
    knec_code = forms.CharField(max_length=20, required=False, label='KNEC centre code (optional)')
    kra_pin = forms.CharField(max_length=15, required=False, label="School's KRA PIN (optional)")
    school_code = forms.CharField(max_length=30, required=False)
    address = forms.CharField(widget=forms.Textarea(attrs={'rows': 2}), required=False)
    phone = forms.CharField(max_length=30, required=False)
    school_email = forms.EmailField(required=False)
    registrant_role = forms.ChoiceField(choices=SchoolProfile.REGISTRANT_ROLES, label='Your role', initial='OWNER')
    registrant_job_title = forms.CharField(max_length=100, required=False, label='Job title (optional)')
    payment_reference = forms.CharField(max_length=100, required=False, label='Payment reference (optional)', help_text='Not needed for the free trial. If you have already paid a subscription, enter the M-Pesa / bank reference.')
    username = forms.CharField(max_length=150, label='Administrator ' + USERNAME_LABEL.lower(), widget=forms.EmailInput)
    admin_name = forms.CharField(max_length=150, label='Administrator full name')
    admin_email = forms.EmailField(label='Administrator email')
    admin_phone = forms.CharField(max_length=20, label='Administrator phone number')
    password1 = forms.CharField(widget=forms.PasswordInput, label='Password')
    password2 = forms.CharField(widget=forms.PasswordInput, label='Confirm password')

    def clean_kra_pin(self):
        return clean_kra_pin(self.cleaned_data.get('kra_pin'))

    def clean_admin_phone(self):
        return clean_phone(self.cleaned_data.get('admin_phone'))

    def clean_admin_name(self):
        parts = self.cleaned_data['admin_name'].split()
        if len(parts) < 2:
            raise ValidationError('Enter at least two names.')
        return ' '.join(parts)

    def clean_username(self):
        username = clean_email_username(self.cleaned_data['username'])
        check_email_ending(username)
        if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username)).exists():
            raise ValidationError('This username is already in use. Choose another username.')
        return username

    def clean_admin_email(self):
        email = self.cleaned_data['admin_email'].strip().lower()
        check_email_ending(email)
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('An account already uses this email. Ask the platform administrator to assign that account to your school.')
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get('password1')
        password2 = cleaned.get('password2')
        if password1:
            try:
                validate_password(password1)
            except ValidationError as exc:
                self.add_error('password1', exc)
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'The passwords do not match.')
        return cleaned


class PlatformSchoolForm(CategoriesMixin, TertiaryFieldsMixin):
    field_order = ['name', 'categories', 'tertiary_type', 'tertiary_type_other', 'tertiary_semesters']
    name = forms.CharField(max_length=180, label='School name')
    categories = forms.MultipleChoiceField(choices=CATEGORY_CHOICES, widget=forms.CheckboxSelectMultiple, required=False,
                                           label='Levels the school offers', initial=['EARLY', 'PRIMARY', 'JUNIOR'], help_text='Tick every level you teach.')
    code = forms.CharField(max_length=30, required=False)
    address = forms.CharField(widget=forms.Textarea(attrs={'rows': 2}), required=False)
    phone = forms.CharField(max_length=30, required=False)
    email = forms.EmailField(required=False)
    admin_username = forms.CharField(max_length=150, required=False, label='Existing username for school administrator')
    activate_now = forms.BooleanField(required=False, initial=True, label='Activate school immediately')

    def clean_admin_username(self):
        username = self.cleaned_data['admin_username'].strip()
        if username and not User.objects.filter(username=username, is_active=True).exists():
            raise ValidationError('No active user was found with that username. Create the user first, or leave this blank.')
        return username


class MembershipAssignmentForm(forms.Form):
    user = forms.ModelChoiceField(queryset=User.objects.filter(is_active=True).order_by('username'))
    roles = forms.ModelMultipleChoiceField(queryset=SchoolRole.objects.none(), required=False, widget=forms.CheckboxSelectMultiple)
    extra_permissions = forms.MultipleChoiceField(choices=PERMISSIONS, required=False, widget=forms.CheckboxSelectMultiple, label='Additional permissions')
    student_profile = forms.ModelChoiceField(queryset=Student.objects.none(), required=False, label='Link student profile', help_text='Required when assigning the Student role.', widget=forms.Select(attrs={'class': 'form-select'}))
    guardian_profile = forms.ModelChoiceField(queryset=Guardian.objects.none(), required=False, label='Link parent/guardian profile', help_text='Required when assigning the Parent/Guardian role.', widget=forms.Select(attrs={'class': 'form-select'}))
    is_active = forms.BooleanField(required=False, initial=True)
    sign_in_phone = forms.CharField(max_length=20, required=False, label='Phone for sign-in codes', help_text=SIGN_IN_PHONE_HELP)

    def __init__(self, *args, school, actor, request=None, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.school = school
        self.actor = actor
        self.request = request
        self.instance = instance
        role_qs = SchoolRole.objects.filter(school=school).order_by('name')
        if not actor.is_superuser:
            held_permissions = set(getattr(request, 'school_permissions', set()))
            blocked = PLATFORM_ONLY_ROLES | (set() if actor_is_school_admin(actor, school) else {ADMIN_ROLE})
            eligible_role_ids = [
                role.pk for role in role_qs
                if role.code not in blocked
                and not ((set(role.permissions or []) & SENSITIVE_GRANTS) - held_permissions)
            ]
            role_qs = role_qs.filter(pk__in=eligible_role_ids)
            self.fields['extra_permissions'].choices = [
                item for item in PERMISSIONS
                if item[0] not in SENSITIVE_GRANTS and item[0] in held_permissions
            ]
        self.fields['roles'].queryset = role_qs
        linked_user = instance.user if instance else None
        student_qs = Student.objects.filter(school=school).filter(Q(user__isnull=True) | Q(user=linked_user)).order_by('last_name', 'first_name')
        guardian_qs = Guardian.objects.filter(school=school).filter(Q(user__isnull=True) | Q(user=linked_user)).order_by('full_name')
        self.fields['student_profile'].queryset = student_qs
        self.fields['guardian_profile'].queryset = guardian_qs
        if instance:
            self.fields['user'].initial = instance.user_id
            self.fields['user'].disabled = True
            self.fields['roles'].initial = instance.roles.all()
            self.fields['extra_permissions'].initial = instance.extra_permissions
            self.fields['is_active'].initial = instance.is_active
            self.fields['student_profile'].initial = Student.objects.filter(school=school, user=instance.user).first()
            self.fields['guardian_profile'].initial = Guardian.objects.filter(school=school, user=instance.user).first()
            from safeguard.models import SignInPhone
            self.fields['sign_in_phone'].initial = SignInPhone.objects.filter(user=instance.user).values_list('phone', flat=True).first() or ''

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('user'):
            return cleaned
        user = cleaned['user']
        if not self.actor.is_superuser:
            role_codes = {role.code for role in cleaned.get('roles', [])}
            if role_codes & PLATFORM_ONLY_ROLES:
                raise ValidationError('Only the platform super administrator can assign that role.')
            if ADMIN_ROLE in role_codes and not actor_is_school_admin(self.actor, self.school):
                raise ValidationError('Only a School Administrator of this school can give the School Administrator role.')
            held = set(getattr(self.request, 'school_permissions', set()))
            if not set(cleaned.get('extra_permissions', [])) <= held:
                raise ValidationError('You cannot grant a permission that you do not hold yourself.')
        if self.instance is not None:
            was_admin = self.instance.is_active and self.instance.roles.filter(code=ADMIN_ROLE).exists()
            stays_admin = cleaned.get('is_active') and any(r.code == ADMIN_ROLE for r in cleaned.get('roles', []))
            if was_admin and not stays_admin and not active_admins(self.school, exclude_membership=self.instance).exists():
                raise ValidationError('This is the last active School Administrator of the school. Give another account the School '
                                      'Administrator role first, so the school is never locked out of user management.')
        selected_roles = cleaned.get('roles', [])
        selected_extra = cleaned.get('extra_permissions', [])
        role_codes = {role.code for role in selected_roles}
        if not self.actor.is_superuser:
            held_permissions = set(getattr(self.request, 'school_permissions', set()))
            requested_sensitive = set(selected_extra) & SENSITIVE_GRANTS
            for role in selected_roles:
                requested_sensitive.update(set(role.permissions or []) & SENSITIVE_GRANTS)
            if requested_sensitive - held_permissions:
                raise ValidationError('Only the platform super administrator can grant sensitive permissions you do not already hold.')
        student_profile = cleaned.get('student_profile')
        guardian_profile = cleaned.get('guardian_profile')
        portal_access = 'portal.view' in selected_extra or any('portal.view' in (role.permissions or []) for role in selected_roles)
        if 'student' in role_codes and not student_profile:
            self.add_error('student_profile', 'Select the student record linked to this login.')
        if 'guardian' in role_codes and not guardian_profile:
            self.add_error('guardian_profile', 'Select the parent/guardian record linked to this login.')
        if student_profile and 'student' not in role_codes:
            self.add_error('student_profile', 'Assign the Student role to link a student profile.')
        if guardian_profile and 'guardian' not in role_codes:
            self.add_error('guardian_profile', 'Assign the Parent/Guardian role to link a guardian profile.')
        if student_profile and Student.all_objects.filter(user=user).exclude(pk=student_profile.pk).exists():
            self.add_error('student_profile', 'This login is already linked to another student profile.')
        if guardian_profile and Guardian.all_objects.filter(user=user).exclude(pk=guardian_profile.pk).exists():
            self.add_error('guardian_profile', 'This login is already linked to another parent/guardian profile.')
        if portal_access and not (student_profile or guardian_profile):
            raise ValidationError('Portal access requires linking a student or parent/guardian record.')
        if not selected_roles and not selected_extra:
            raise ValidationError('Assign at least one role or additional permission.')
        existing = SchoolMembership.objects.filter(school=self.school, user=user)
        if self.instance:
            existing = existing.exclude(pk=self.instance.pk)
        if existing.exists():
            # A membership already exists: edit it rather than creating a duplicate.
            raise ValidationError('This user is already assigned to the school. Open their existing membership to edit it.')
        if user.is_superuser and not self.actor.is_superuser:
            raise ValidationError('Only a platform super administrator can change another super administrator account.')
        return cleaned

    def clean_sign_in_phone(self):
        return clean_phone(self.cleaned_data.get('sign_in_phone'))


class SchoolUserCreateForm(forms.Form):
    """Create a login and assign school-scoped roles in one controlled action."""
    username = forms.CharField(max_length=150, label=USERNAME_LABEL, widget=forms.EmailInput(attrs={'class': 'form-control'}))
    first_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control'}))
    last_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={'class': 'form-control'}))
    email = forms.EmailField(required=False, widget=forms.EmailInput(attrs={'class': 'form-control'}))
    password1 = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control'}), label='Initial password')
    password2 = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control'}), label='Confirm initial password')
    USER_TYPE_ROLE_CODES = {
        'academic': {'school-admin', 'principal', 'deputy-principal', 'dos', 'examination-officer'},
        'finance': {'bursar'},
        'teaching': {'teacher'},
        'library': {'librarian'},
        'student': {'student'},
        'guardian': {'guardian'},
    }
    user_type = forms.ChoiceField(choices=[
        ('academic', 'School leadership / academic administration'),
        ('finance', 'Finance / Bursar'),
        ('teaching', 'Teaching staff'),
        ('library', 'Library staff'),
        ('student', 'Student'),
        ('guardian', 'Parent / Guardian'),
    ], widget=forms.Select(attrs={'class': 'form-select'}), label='User type')
    roles = forms.ModelMultipleChoiceField(queryset=SchoolRole.objects.none(), widget=forms.CheckboxSelectMultiple, required=True)
    extra_permissions = forms.MultipleChoiceField(choices=PERMISSIONS, required=False, widget=forms.CheckboxSelectMultiple, label='Additional permissions')
    student_profile = forms.ModelChoiceField(queryset=Student.objects.none(), required=False, label='Link student profile', help_text='Required when assigning the Student role.', widget=forms.Select(attrs={'class': 'form-select'}))
    guardian_profile = forms.ModelChoiceField(queryset=Guardian.objects.none(), required=False, label='Link parent/guardian profile', help_text='Required when assigning the Parent/Guardian role.', widget=forms.Select(attrs={'class': 'form-select'}))
    is_active = forms.BooleanField(required=False, initial=True, label='Enable account for this school')
    sign_in_phone = forms.CharField(max_length=20, label='Phone number', help_text=SIGN_IN_PHONE_HELP)

    def __init__(self, *args, school, actor, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.school, self.actor, self.request = school, actor, request
        role_qs = SchoolRole.objects.filter(school=school).order_by('name')
        selected_user_type = (self.data.get('user_type') or self.initial.get('user_type') or '').strip()
        if selected_user_type in self.USER_TYPE_ROLE_CODES:
            role_qs = role_qs.filter(code__in=self.USER_TYPE_ROLE_CODES[selected_user_type])
        elif self.is_bound:
            role_qs = role_qs.none()
        if not actor.is_superuser:
            held = set(getattr(request, 'school_permissions', set()))
            blocked = PLATFORM_ONLY_ROLES | (set() if actor_is_school_admin(actor, school) else {ADMIN_ROLE})
            eligible_role_ids = [
                role.pk for role in role_qs
                if role.code not in blocked
                and not ((set(role.permissions or []) & SENSITIVE_GRANTS) - held)
            ]
            role_qs = role_qs.filter(pk__in=eligible_role_ids)
            self.fields['extra_permissions'].choices = [
                item for item in PERMISSIONS if item[0] not in SENSITIVE_GRANTS and item[0] in held
            ]
        self.fields['roles'].queryset = role_qs
        self.fields['student_profile'].queryset = Student.objects.filter(school=school, user__isnull=True).order_by('last_name', 'first_name')
        self.fields['guardian_profile'].queryset = Guardian.objects.filter(school=school, user__isnull=True).order_by('full_name')
        for field in self.fields.values():
            if not isinstance(field.widget, forms.CheckboxSelectMultiple):
                existing = field.widget.attrs.get('class', '')
                field.widget.attrs['class'] = (existing + ' form-control').strip()

    def clean_username(self):
        username = clean_email_username(self.cleaned_data['username'])
        check_email_ending(username)
        if User.objects.filter(Q(username__iexact=username) | Q(email__iexact=username)).exists():
            raise ValidationError('This username already exists.')
        return username

    def clean_sign_in_phone(self):
        return clean_phone(self.cleaned_data.get('sign_in_phone'))

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        if email:
            check_email_ending(email)
        if email and User.objects.filter(email__iexact=email).exists():
            raise ValidationError('This email is already used by another account.')
        return email

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get('password1'), cleaned.get('password2')
        if password1:
            try:
                validate_password(password1)
            except ValidationError as exc:
                self.add_error('password1', exc)
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'The passwords do not match.')
        if not cleaned.get('roles') and not cleaned.get('extra_permissions'):
            raise ValidationError('Assign at least one role or additional permission.')
        roles = cleaned.get('roles', [])
        role_codes = {role.code for role in roles}
        selected_user_type = cleaned.get('user_type')
        allowed_role_codes = self.USER_TYPE_ROLE_CODES.get(selected_user_type, set())
        if role_codes - allowed_role_codes:
            raise ValidationError('Select roles that match the selected user type. Change the user type before assigning a different role.')
        if not self.actor.is_superuser:
            held_permissions = set(getattr(self.request, 'school_permissions', set()))
            requested_sensitive = set(cleaned.get('extra_permissions', [])) & SENSITIVE_GRANTS
            for role in roles:
                requested_sensitive.update(set(role.permissions or []) & SENSITIVE_GRANTS)
            if requested_sensitive - held_permissions:
                raise ValidationError('Only the platform super administrator can grant sensitive permissions you do not already hold.')
        student_profile = cleaned.get('student_profile')
        guardian_profile = cleaned.get('guardian_profile')
        portal_access = 'portal.view' in cleaned.get('extra_permissions', []) or any('portal.view' in (role.permissions or []) for role in roles)
        if 'student' in role_codes and not student_profile:
            self.add_error('student_profile', 'Select the student record linked to this login.')
        if 'guardian' in role_codes and not guardian_profile:
            self.add_error('guardian_profile', 'Select the parent/guardian record linked to this login.')
        if student_profile and 'student' not in role_codes:
            self.add_error('student_profile', 'Assign the Student role to link a student profile.')
        if guardian_profile and 'guardian' not in role_codes:
            self.add_error('guardian_profile', 'Assign the Parent/Guardian role to link a guardian profile.')
        if portal_access and not (student_profile or guardian_profile):
            raise ValidationError('Portal access requires linking a student or parent/guardian record.')
        if not self.actor.is_superuser:
            role_codes = {role.code for role in cleaned.get('roles', [])}
            if role_codes & PLATFORM_ONLY_ROLES:
                raise ValidationError('Only the platform super administrator can assign that role.')
            if ADMIN_ROLE in role_codes and not actor_is_school_admin(self.actor, self.school):
                raise ValidationError('Only a School Administrator of this school can give the School Administrator role.')
            held = set(getattr(self.request, 'school_permissions', set()))
            if not set(cleaned.get('extra_permissions', [])) <= held:
                raise ValidationError('You cannot grant a permission that you do not hold yourself.')
        return cleaned

    def create_user_and_membership(self):
        cd = self.cleaned_data
        from .access_control import STAFF_ROLE_CODES
        with transaction.atomic():
            user = User.objects.create_user(
                username=cd['username'], email=cd.get('email') or cd['username'],
                password=cd['password1'], first_name=cd['first_name'].strip(),
                last_name=cd.get('last_name', '').strip(),
                is_staff=any(role.code in STAFF_ROLE_CODES for role in cd['roles']),
            )
            membership = SchoolMembership.objects.create(
                school=self.school, user=user, is_active=cd['is_active'], invited_by=self.actor,
                extra_permissions=cd.get('extra_permissions', []),
            )
            membership.roles.set(cd['roles'])
            save_sign_in_phone(user, cd.get('sign_in_phone'))
            if cd.get('student_profile'):
                profile = cd['student_profile']
                profile.user = user
                profile.save(update_fields=['user', 'updated_at'])
            if cd.get('guardian_profile'):
                profile = cd['guardian_profile']
                profile.user = user
                profile.save(update_fields=['user', 'updated_at'])
        return user, membership


def save_sign_in_phone(user, phone):
    from safeguard.models import SignInPhone
    phone = (phone or '').strip()
    if phone:
        SignInPhone.objects.update_or_create(user=user, defaults={'phone': phone})
    else:
        SignInPhone.objects.filter(user=user).delete()
