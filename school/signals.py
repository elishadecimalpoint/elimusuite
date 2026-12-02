"""Automatic GL hooks for writes performed through Django ORM/admin as well as views."""
from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import FeeCharge, Payment, Expense, PaymentVoucher, PettyCashTransaction, SupplierInvoice, CashbookAdjustment
from .gl_services import post_fee_charge, post_payment, post_expense, post_voucher_payment, post_petty_cash, post_supplier_invoice, post_cashbook_adjustment

@receiver(post_save, sender=FeeCharge, dispatch_uid='school_gl_fee_charge')
def gl_fee_charge(sender, instance, created, **kwargs):
    if created: post_fee_charge(instance)

@receiver(post_save, sender=Payment, dispatch_uid='school_gl_payment')
def gl_payment(sender, instance, created, **kwargs):
    if created: post_payment(instance)

@receiver(post_save, sender=Expense, dispatch_uid='school_gl_expense')
def gl_expense(sender, instance, created, **kwargs):
    if created: post_expense(instance)

@receiver(post_save, sender=PaymentVoucher, dispatch_uid='school_gl_voucher')
def gl_voucher(sender, instance, created, **kwargs):
    if instance.status == 'PAID': post_voucher_payment(instance)

@receiver(post_save, sender=PettyCashTransaction, dispatch_uid='school_gl_petty_cash')
def gl_petty_cash(sender, instance, created, **kwargs):
    if instance.approved: post_petty_cash(instance)

@receiver(post_save, sender=SupplierInvoice, dispatch_uid='school_gl_supplier_invoice')
def gl_supplier_invoice(sender, instance, created, **kwargs):
    if instance.status == 'POSTED': post_supplier_invoice(instance)

@receiver(post_save, sender=CashbookAdjustment, dispatch_uid='school_gl_cashbook_adjustment')
def gl_cashbook_adjustment(sender, instance, created, **kwargs):
    if instance.approved_by_id: post_cashbook_adjustment(instance)


# Cross-school many-to-many relationships are rejected before association.
from django.db.models.signals import m2m_changed
from django.core.exceptions import ValidationError
from .models import Student, Guardian, Subject, ClassLevel, SchoolMembership, SchoolRole


def _assert_same_school(instance, related_model, related_ids, field_label):
    if not related_ids:
        return
    instance_school_id = getattr(instance, 'school_id', None)
    manager = getattr(related_model, 'all_objects', related_model._base_manager)
    wrong = manager.filter(pk__in=related_ids).exclude(school_id=instance_school_id).exists()
    if wrong:
        raise ValidationError(f'{field_label} must belong to the same school.')


@receiver(m2m_changed, sender=Student.guardians.through, dispatch_uid='school_m2m_same_tenant_student_guardians')
def student_guardians_same_school(sender, instance, action, reverse, pk_set, **kwargs):
    if action != 'pre_add' or not pk_set:
        return
    if reverse:
        student_school = Student.all_objects.filter(pk__in=pk_set).values_list('school_id', flat=True).distinct()
        if student_school.count() > 1 or (student_school.exists() and student_school.first() != instance.school_id):
            raise ValidationError('Student and guardian must belong to the same school.')
    else:
        _assert_same_school(instance, Guardian, pk_set, 'Guardians')


@receiver(m2m_changed, sender=Subject.class_level.through, dispatch_uid='school_m2m_same_tenant_subject_classes')
def subject_classes_same_school(sender, instance, action, reverse, pk_set, **kwargs):
    if action != 'pre_add' or not pk_set:
        return
    if reverse:
        _assert_same_school(instance, Subject, pk_set, 'Subjects')
    else:
        _assert_same_school(instance, ClassLevel, pk_set, 'Classes')


@receiver(m2m_changed, sender=SchoolMembership.roles.through, dispatch_uid='school_m2m_same_tenant_membership_roles')
def membership_roles_same_school(sender, instance, action, reverse, pk_set, **kwargs):
    if action != 'pre_add' or not pk_set:
        return
    if reverse:
        membership_school_ids = SchoolMembership.objects.filter(pk__in=pk_set).values_list('school_id', flat=True).distinct()
        if membership_school_ids.count() > 1 or (membership_school_ids.exists() and membership_school_ids.first() != instance.school_id):
            raise ValidationError('A role can only be assigned within its own school.')
    else:
        _assert_same_school(instance, SchoolRole, pk_set, 'Roles')
