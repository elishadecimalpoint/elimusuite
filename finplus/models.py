from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, Term

D = Decimal


# ------------------------------------------------------------------ fee payment plans
class PaymentPlan(TenantModel):
    STATUS = [('ACTIVE', 'Active'), ('COMPLETED', 'Completed'), ('CANCELLED', 'Cancelled')]
    FREQ = [('WEEKLY', 'Weekly'), ('FORTNIGHTLY', 'Every two weeks'), ('MONTHLY', 'Monthly')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='payment_plans')
    created_on = models.DateField(default=timezone.localdate)
    start_date = models.DateField(help_text='Date of the first instalment.')
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(D('1.00'))])
    instalments = models.PositiveSmallIntegerField(default=3)
    frequency = models.CharField(max_length=12, choices=FREQ, default='MONTHLY')
    agreed_by = models.CharField('Agreed with (parent / guardian)', max_length=160, blank=True)
    note = models.CharField(max_length=240, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='ACTIVE')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']


class PlanInstalment(TenantModel):
    plan = models.ForeignKey(PaymentPlan, on_delete=models.CASCADE, related_name='schedule')
    number = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ['number']


# ------------------------------------------------------------------ funds
class Fund(TenantModel):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=12, blank=True)
    restricted = models.BooleanField(default=False, help_text='Restricted funds (e.g. capitation for a set purpose, donor money) cannot be spent beyond their balance.')
    description = models.CharField(max_length=240, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['school', 'name'], name='uq_fund_name')]

    def __str__(self):
        return self.name

    def balance(self):
        t = self.transactions.all()
        inc = sum((x.amount for x in t if x.kind in ('IN', 'TRANSFER_IN')), D('0'))
        out = sum((x.amount for x in t if x.kind in ('OUT', 'TRANSFER_OUT')), D('0'))
        return inc - out


class FundTransaction(TenantModel):
    KIND = [('IN', 'Money received into the fund'), ('OUT', 'Money spent from the fund'), ('TRANSFER_IN', 'Transfer in'), ('TRANSFER_OUT', 'Transfer out')]
    METHOD = [('BANK', 'Bank'), ('CASH', 'Cash'), ('MPESA', 'M-Pesa'), ('CHEQUE', 'Cheque')]
    fund = models.ForeignKey(Fund, on_delete=models.PROTECT, related_name='transactions')
    date = models.DateField(default=timezone.localdate)
    kind = models.CharField(max_length=12, choices=KIND)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(D('0.01'))])
    description = models.CharField(max_length=240)
    category = models.CharField(max_length=100, blank=True, help_text='For spending: what it was for (e.g. repairs, books), used to pick the expense account.')
    method = models.CharField(max_length=8, choices=METHOD, default='BANK')
    reference = models.CharField(max_length=100, blank=True)
    transfer_group = models.CharField(max_length=40, blank=True, db_index=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-date', '-pk']


# ------------------------------------------------------------------ leases (IPSAS 13)
class Lease(TenantModel):
    ROLE = [('LESSEE', 'The school leases it (pays rent)'), ('LESSOR', 'The school leases it out (receives rent)')]
    KIND = [('OPERATING', 'Operating lease'), ('FINANCE', 'Finance lease (school as lessee)')]
    FREQ = [('MONTHLY', 'Monthly'), ('TERMLY', 'Every term (4 months)'), ('ANNUAL', 'Yearly')]
    STATUS = [('ACTIVE', 'Active'), ('ENDED', 'Ended')]
    METHOD = [('BANK', 'Bank'), ('CASH', 'Cash'), ('MPESA', 'M-Pesa'), ('CHEQUE', 'Cheque')]
    role = models.CharField(max_length=7, choices=ROLE, default='LESSEE')
    kind = models.CharField(max_length=9, choices=KIND, default='OPERATING')
    asset = models.CharField('What is leased', max_length=160, help_text='E.g. school bus, photocopier, playground land, canteen.')
    counterparty = models.CharField('Other party', max_length=160, help_text='The lessor (if you pay) or the tenant (if you receive).')
    start_date = models.DateField()
    end_date = models.DateField()
    payment = models.DecimalField('Rent / payment per period', max_digits=12, decimal_places=2, validators=[MinValueValidator(D('0.01'))])
    frequency = models.CharField(max_length=8, choices=FREQ, default='MONTHLY')
    deposit = models.DecimalField(max_digits=12, decimal_places=2, default=D('0.00'))
    discount_rate = models.DecimalField('Interest rate per year (%), finance leases', max_digits=5, decimal_places=2, default=D('0.00'))
    status = models.CharField(max_length=6, choices=STATUS, default='ACTIVE')
    notes = models.CharField(max_length=240, blank=True)
    present_value = models.DecimalField(max_digits=14, decimal_places=2, default=D('0.00'), editable=False)
    recognised = models.BooleanField(default=False, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-start_date']

    def __str__(self):
        return f'{self.asset} ({self.counterparty})'


class LeaseLine(TenantModel):
    """One scheduled payment. For finance leases it also carries the interest/principal split."""
    lease = models.ForeignKey(Lease, on_delete=models.CASCADE, related_name='lines')
    number = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    payment = models.DecimalField(max_digits=14, decimal_places=2)
    interest = models.DecimalField(max_digits=14, decimal_places=2, default=D('0.00'))
    principal = models.DecimalField(max_digits=14, decimal_places=2, default=D('0.00'))
    closing_balance = models.DecimalField(max_digits=14, decimal_places=2, default=D('0.00'))
    paid_on = models.DateField(null=True, blank=True)
    method = models.CharField(max_length=8, choices=Lease.METHOD, blank=True)
    reference = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['number']
