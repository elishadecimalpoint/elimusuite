from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import SchoolProfile, SchoolRole, SchoolMembership, Student, Guardian
from .access_control import ensure_default_roles, ROLE_SPECS, STAFF_ROLE_CODES, SENSITIVE_GRANTS, permissions_for_membership
from .subscription import start_trial, platform_payment_details, TRIAL_DAYS
from .access_forms import SchoolRegistrationForm, PlatformSchoolForm, MembershipAssignmentForm, SchoolUserCreateForm, category_flags, tertiary_settings, save_sign_in_phone

User = get_user_model()


def sync_user_profiles(user, school, student_profile=None, guardian_profile=None):
    """Keep portal-role assignments and linked student/guardian records in sync.

    Only profiles in the selected school are changed. If a portal role is removed,
    its profile is unlinked rather than deleting the student or guardian record.
    """
    current_student = Student.objects.filter(school=school, user=user).first()
    if current_student and (not student_profile or current_student.pk != student_profile.pk):
        current_student.user = None
        current_student.save(update_fields=['user', 'updated_at'])
    if student_profile:
        if student_profile.school_id != school.pk:
            raise ValueError('The selected student profile belongs to another school.')
        linked_elsewhere = Student.all_objects.filter(user=user).exclude(pk=student_profile.pk).exists()
        if linked_elsewhere:
            raise ValueError('This login is already linked to another student profile.')
        if student_profile.user_id != user.pk:
            student_profile.user = user
            student_profile.save(update_fields=['user', 'updated_at'])

    current_guardian = Guardian.objects.filter(school=school, user=user).first()
    if current_guardian and (not guardian_profile or current_guardian.pk != guardian_profile.pk):
        current_guardian.user = None
        current_guardian.save(update_fields=['user', 'updated_at'])
    if guardian_profile:
        if guardian_profile.school_id != school.pk:
            raise ValueError('The selected parent/guardian profile belongs to another school.')
        linked_elsewhere = Guardian.all_objects.filter(user=user).exclude(pk=guardian_profile.pk).exists()
        if linked_elsewhere:
            raise ValueError('This login is already linked to another parent/guardian profile.')
        if guardian_profile.user_id != user.pk:
            guardian_profile.user = user
            guardian_profile.save(update_fields=['user', 'updated_at'])


def school_register(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    form = SchoolRegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(
                username=cd['username'], email=cd['admin_email'],
                password=cd['password1'], first_name=cd['admin_name'].strip(),
                is_staff=True,
            )
            school = SchoolProfile.objects.create(
                name=cd['school_name'].strip(), **category_flags(cd['categories']), **tertiary_settings(cd),
                code=cd['school_code'].strip(), address=cd['address'].strip(),
                phone=cd['phone'].strip(), email=cd['school_email'].strip(),
                status='ACTIVE', created_by=user,
                payment_reference=cd.get('payment_reference', '').strip(),
                registered_name=cd.get('registered_name', '').strip(), ownership=cd.get('ownership') or 'PRIVATE',
                moe_registration_number=cd.get('moe_registration_number', '').strip(), knec_code=cd.get('knec_code', '').strip(),
                kra_pin=cd.get('kra_pin', ''), registrant_role=cd.get('registrant_role', ''), registrant_job_title=cd.get('registrant_job_title', '').strip(),
            )
            save_sign_in_phone(user, cd['admin_phone'])
            start_trial(school)
            school.save()
            ensure_default_roles(school)
            membership = SchoolMembership.objects.create(school=school, user=user, is_active=True)
            membership.roles.add(SchoolRole.objects.get(school=school, code='school-admin'))
        return render(request, 'school/school_registration_submitted.html', {'school': school, 'admin_username': user.username})
    from .pricing import price_text
    return render(request, 'school/school_register.html', {'form': form, 'trial_days': TRIAL_DAYS, 'price_text': price_text()})


@login_required
def school_pending(request):
    school = getattr(request, 'current_school', None)
    if request.method == 'POST' and school and school.status == 'PENDING':
        is_admin = SchoolMembership.objects.filter(school=school, user=request.user, is_active=True, roles__code__in=['school-admin', 'principal']).exists()
        ref = (request.POST.get('payment_reference') or '').strip().upper()[:100]
        if is_admin and ref:
            school.payment_reference = ref
            school.payment_submitted_at = timezone.now()
            school.save(update_fields=['payment_reference', 'payment_submitted_at', 'updated_at'])
            messages.success(request, 'Thank you. Your payment reference was sent to esedu for confirmation; you will regain access once it is approved.')
        else:
            messages.error(request, 'Only the school administrator or principal can submit the payment reference.')
        return redirect('school_pending')
    from .pricing import quotes_for
    return render(request, 'school/school_pending.html', {'school': school, 'pay': platform_payment_details(), 'trial_days': TRIAL_DAYS,
                                                         'quotes': quotes_for(school) if school else None})


@login_required
def school_invoice(request):
    """Pro-forma subscription invoice for the signed-in school (works while active or awaiting payment)."""
    from django.http import HttpResponse, Http404
    from .pricing import quote_school, invoice_pdf
    school = getattr(request, 'current_school', None)
    if not school or not (request.user.is_superuser or SchoolMembership.objects.filter(school=school, user=request.user, is_active=True).exists()):
        raise Http404
    plan = 'TERM' if (request.GET.get('plan') or '').lower().startswith('t') else 'YEAR'
    q = quote_school(school, plan)
    year = timezone.localdate().year
    if plan == 'TERM':
        number = f'ES-{school.code or school.pk}-{year}-T'
        desc = f'esedu termly subscription (one term, {year}) — {school.name}'
    else:
        number = f'ES-{school.code or school.pk}-{year}'
        desc = f'esedu annual subscription {year}/{year + 1} — {school.name}'
    pdf = invoice_pdf(to_name=school.name, to_lines=[school.address, school.phone, school.email], items=[(desc, 1, q['gross'])], number=number)
    r = HttpResponse(pdf, content_type='application/pdf')
    r['Content-Disposition'] = f'inline; filename="{number}.pdf"'
    return r


def school_no_access(request):
    return render(request, 'school/school_no_access.html')


@login_required
def school_select(request):
    if request.user.is_superuser:
        schools = SchoolProfile.objects.filter(status='ACTIVE').order_by('name')
    else:
        schools = SchoolProfile.objects.filter(memberships__user=request.user, memberships__is_active=True, status='ACTIVE').distinct().order_by('name')
    if request.method == 'POST':
        try:
            school_id = int(request.POST.get('school_id', ''))
        except (TypeError, ValueError):
            school_id = 0
        selected = schools.filter(pk=school_id).first()
        if not selected:
            messages.error(request, 'Select a school you are authorized to access.')
        else:
            request.session['active_school_id'] = selected.pk
            return redirect('dashboard')
    return render(request, 'school/school_select.html', {'schools': schools})


@user_passes_test(lambda user: user.is_authenticated and user.is_superuser, login_url='login')
def platform_school_list(request):
    from .pricing import quote_school, term_price, annual_price, vat_rate
    schools = list(SchoolProfile.objects.all().order_by('status', 'name').prefetch_related('memberships'))
    for sc in schools:
        sc.quote = quote_school(sc, 'YEAR')
    return render(request, 'school/platform_schools.html', {'schools': schools, 'term_price': term_price(), 'annual_price': annual_price(), 'vat_rate': vat_rate(),
                                                            'annual_total': sum(sc.quote['total'] for sc in schools if sc.status != 'SUSPENDED')})


@user_passes_test(lambda user: user.is_authenticated and user.is_superuser, login_url='login')
def platform_school_create(request):
    form = PlatformSchoolForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        # Even platform-created schools must pass the payment verification gate.
        status = 'PENDING'
        with transaction.atomic():
            school = SchoolProfile.objects.create(
                name=cd['name'].strip(), **category_flags(cd['categories']), **tertiary_settings(cd), code=cd['code'].strip(),
                address=cd['address'].strip(), phone=cd['phone'].strip(), email=cd['email'].strip(),
                status=status, created_by=request.user,
            )
            ensure_default_roles(school)
            if cd['admin_username']:
                user = User.objects.get(username=cd['admin_username'], is_active=True)
                membership, _ = SchoolMembership.objects.get_or_create(school=school, user=user, defaults={'is_active': True, 'invited_by': request.user})
                membership.roles.add(SchoolRole.objects.get(school=school, code='school-admin'))
                user.is_staff = True
                user.save(update_fields=['is_staff'])
        messages.success(request, f'{school.name} was created as pending. Verify payment before activating it.')
        return redirect('platform_school_list')
    return render(request, 'school/platform_school_form.html', {'form': form})


@login_required
@require_POST
def platform_school_action(request, pk, action):
    if not request.user.is_superuser:
        return HttpResponseForbidden('Only the platform super administrator can change school status.')
    school = get_object_or_404(SchoolProfile, pk=pk)
    if action in {'approve', 'activate'}:
        if school.payment_status != 'VERIFIED':
            messages.error(request, 'This school cannot be activated until its payment has been verified by the platform administrator.')
            return redirect('platform_school_list')
        school.status = 'ACTIVE'
        school.pending_reason = ''
        school.reviewed_by = request.user
        school.approved_at = timezone.now()
        ensure_default_roles(school)
        school.save(update_fields=['status', 'pending_reason', 'reviewed_by', 'approved_at', 'updated_at'])
        messages.success(request, f'{school.name} is now active.')
    elif action == 'verify-payment':
        reference = (request.POST.get('payment_reference') or school.payment_reference).strip()
        if not reference:
            messages.error(request, 'Enter the payment transaction reference before verifying payment.')
            return redirect('platform_school_list')
        school.payment_reference = reference
        school.payment_status = 'VERIFIED'
        school.payment_verified_at = timezone.now()
        school.payment_verified_by = request.user
        school.save(update_fields=['payment_reference', 'payment_status', 'payment_verified_at', 'payment_verified_by', 'updated_at'])
        messages.success(request, f'Payment for {school.name} has been marked as verified. You may now activate the school.')
    elif action == 'extend-trial':
        try:
            days = max(1, min(int(request.POST.get('days') or 14), 365))
        except ValueError:
            days = 14
        base = max(school.trial_ends_on or timezone.localdate(), timezone.localdate())
        school.trial_ends_on = base + timezone.timedelta(days=days)
        if school.status == 'PENDING' and school.pending_reason == 'TRIAL_ENDED':
            school.status, school.pending_reason = 'ACTIVE', ''
        school.save(update_fields=['trial_ends_on', 'status', 'pending_reason', 'updated_at'])
        messages.success(request, f'Trial for {school.name} extended to {school.trial_ends_on:%d %b %Y}.')
    elif action == 'suspend':
        school.status = 'SUSPENDED'
        school.reviewed_by = request.user
        school.save(update_fields=['status', 'reviewed_by', 'updated_at'])
        messages.success(request, f'{school.name} has been suspended.')
    elif action == 'deactivate':
        school.status = 'PENDING'
        school.reviewed_by = request.user
        school.save(update_fields=['status', 'reviewed_by', 'updated_at'])
        messages.success(request, f'{school.name} has been returned to pending approval.')
    else:
        messages.error(request, 'Unknown school action.')
    return redirect('platform_school_list')


@login_required
def school_user_access(request):
    school = getattr(request, 'current_school', None)
    if not school or not (request.user.is_superuser or 'users.manage' in getattr(request, 'school_permissions', set())):
        return HttpResponseForbidden('Only an authorized school administrator can assign user roles.')
    if request.method == 'POST' and request.POST.get('form_action') == 'create_user':
        create_form = SchoolUserCreateForm(request.POST, school=school, actor=request.user, request=request)
        form = MembershipAssignmentForm(school=school, actor=request.user, request=request)
        if create_form.is_valid():
            user, membership = create_form.create_user_and_membership()
            messages.success(request, f'Account {user.username} was created and assigned access for {school.name}.')
            return redirect('school_user_access')
    else:
        form = MembershipAssignmentForm(request.POST or None, school=school, actor=request.user, request=request)
        create_form = SchoolUserCreateForm(school=school, actor=request.user, request=request)
        if request.method == 'POST' and form.is_valid():
            cd = form.cleaned_data
            with transaction.atomic():
                membership, created = SchoolMembership.objects.get_or_create(
                    school=school, user=cd['user'],
                    defaults={'is_active': cd['is_active'], 'invited_by': request.user},
                )
                membership.is_active = cd['is_active']
                membership.extra_permissions = cd['extra_permissions']
                membership.invited_by = request.user
                membership.save(update_fields=['is_active', 'extra_permissions', 'invited_by', 'updated_at'])
                membership.roles.set(cd['roles'])
                sync_user_profiles(
                    cd['user'], school, cd.get('student_profile'), cd.get('guardian_profile')
                )
                save_sign_in_phone(cd['user'], cd.get('sign_in_phone'))
                # Django's is_staff is only for admin-site eligibility; app RBAC is enforced separately.
                is_staff_role = any(role.code in STAFF_ROLE_CODES for role in cd['roles'])
                other_staff_memberships = SchoolMembership.objects.filter(user=cd['user'], is_active=True).exclude(pk=membership.pk).prefetch_related('roles')
                is_staff_role = is_staff_role or any(r.code in STAFF_ROLE_CODES for m in other_staff_memberships for r in m.roles.all())
                if not cd['user'].is_superuser and cd['user'].is_staff != is_staff_role:
                    cd['user'].is_staff = is_staff_role
                    cd['user'].save(update_fields=['is_staff'])
            messages.success(request, f'Access for {cd["user"].username} was saved.')
            return redirect('school_user_access')
    memberships = SchoolMembership.objects.filter(school=school).select_related('user').prefetch_related('roles').order_by('user__username')
    return render(request, 'school/school_user_access.html', {'form': form, 'create_form': create_form, 'memberships': memberships, 'school': school})


@login_required
def school_user_edit(request, pk):
    school = getattr(request, 'current_school', None)
    if not school or not (request.user.is_superuser or 'users.manage' in getattr(request, 'school_permissions', set())):
        return HttpResponseForbidden('Only an authorized school administrator can assign user roles.')
    membership = get_object_or_404(SchoolMembership, pk=pk, school=school)
    if not request.user.is_superuser:
        held_permissions = set(getattr(request, 'school_permissions', set()))
        target_permissions = permissions_for_membership(membership)
        if (target_permissions & SENSITIVE_GRANTS) - held_permissions:
            return HttpResponseForbidden(
                'This account holds sensitive permissions that only the platform super administrator can change.'
            )
    form = MembershipAssignmentForm(request.POST or None, school=school, actor=request.user, request=request, instance=membership)
    if request.method == 'POST' and form.is_valid():
        cd = form.cleaned_data
        target_user = membership.user
        with transaction.atomic():
            membership.is_active = cd['is_active']
            membership.extra_permissions = cd['extra_permissions']
            membership.roles.set(cd['roles'])
            sync_user_profiles(
                target_user, school, cd.get('student_profile'), cd.get('guardian_profile')
            )
            save_sign_in_phone(target_user, cd.get('sign_in_phone'))
            membership.invited_by = request.user
            membership.save(update_fields=['is_active', 'extra_permissions', 'invited_by', 'updated_at'])
            other_staff_memberships = SchoolMembership.objects.filter(user=target_user, is_active=True).exclude(pk=membership.pk).prefetch_related('roles')
            staff_role = any(r.code in STAFF_ROLE_CODES for r in cd['roles']) or any(r.code in STAFF_ROLE_CODES for m in other_staff_memberships for r in m.roles.all())
            if not target_user.is_superuser and target_user.is_staff != staff_role:
                target_user.is_staff = staff_role
                target_user.save(update_fields=['is_staff'])
        messages.success(request, f'Access for {target_user.username} was updated.')
        return redirect('school_user_access')
    return render(request, 'school/school_user_edit.html', {'form': form, 'membership': membership, 'school': school})
