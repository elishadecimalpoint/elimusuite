"""Payroll for staff the school pays itself: support staff and BOM teachers (TSC teachers are paid by TSC)."""
from decimal import Decimal

from django.conf import settings
from django.db import models

from school.models import TenantModel, StaffMember

# Kenya, monthly, as at 2026 (Finance Act 2026 left PAYE unchanged; NSSF Year 4 from Feb 2026). All editable per school.
DEFAULT_BANDS = [[24000, 10], [8333, 25], [467667, 30], [300000, 32.5], [None, 35]]


class PayrollSettings(TenantModel):
    paye_bands = models.JSONField(default=list, help_text='Monthly bands: [[width, rate%], …], last width empty = rest.')
    personal_relief = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('2400'))
    nssf_rate = models.DecimalField('NSSF employee rate %', max_digits=5, decimal_places=2, default=Decimal('6'))
    nssf_lower_limit = models.DecimalField('NSSF lower earnings limit', max_digits=10, decimal_places=2, default=Decimal('9000'))
    nssf_upper_limit = models.DecimalField('NSSF upper earnings limit', max_digits=10, decimal_places=2, default=Decimal('108000'))
    shif_rate = models.DecimalField('SHIF rate %', max_digits=5, decimal_places=2, default=Decimal('2.75'))
    shif_minimum = models.DecimalField('SHIF minimum', max_digits=10, decimal_places=2, default=Decimal('300'))
    housing_levy_rate = models.DecimalField('Housing levy rate % (employee and employer)', max_digits=5, decimal_places=2, default=Decimal('1.5'))
    deduct_before_paye = models.BooleanField('NSSF, SHIF and housing levy reduce taxable pay', default=True,
                                             help_text='Tax Laws (Amendment) Act 2024: on from 27 Dec 2024.')
    payslip_note = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school'], name='uq_payroll_settings_school')]

    @classmethod
    def load(cls):
        obj = cls.objects.first()
        if not obj:
            obj = cls.objects.create(paye_bands=DEFAULT_BANDS)
        return obj


class PayProfile(TenantModel):
    CATEGORY = [('SUPPORT', 'Support staff'), ('BOM', 'BOM teacher'), ('INTERN', 'Intern / casual'), ('OTHER', 'Other')]
    METHOD = [('BANK', 'Bank transfer'), ('MPESA', 'M-Pesa'), ('CASH', 'Cash'), ('CHEQUE', 'Cheque')]
    staff = models.OneToOneField(StaffMember, on_delete=models.PROTECT, related_name='pay_profile')
    category = models.CharField(max_length=10, choices=CATEGORY, default='SUPPORT')
    designation = models.CharField(max_length=80, blank=True, help_text='e.g. Cook, Watchman, Secretary, BOM Mathematics teacher')
    basic_salary = models.DecimalField(max_digits=12, decimal_places=2)
    kra_pin = models.CharField('KRA PIN', max_length=20, blank=True)
    nssf_number = models.CharField('NSSF number', max_length=30, blank=True)
    shif_number = models.CharField('SHA / SHIF number', max_length=30, blank=True)
    payment_method = models.CharField(max_length=8, choices=METHOD, default='BANK')
    bank_name = models.CharField(max_length=60, blank=True)
    bank_branch = models.CharField(max_length=60, blank=True)
    bank_code = models.CharField('Bank code', max_length=10, blank=True, help_text='CBK bank code for bulk EFT files, e.g. 01 KCB, 68 Equity, 11 Co-op.')
    branch_code = models.CharField('Branch code', max_length=10, blank=True)
    id_number = models.CharField('National ID number', max_length=20, blank=True)
    account_number = models.CharField(max_length=40, blank=True)
    mpesa_phone = models.CharField('M-Pesa phone', max_length=20, blank=True)
    paye_amount = models.DecimalField('PAYE amount (KES)', max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text='Leave blank to calculate PAYE. Enter an amount (0 or more) to deduct exactly that.')
    shif_amount = models.DecimalField('SHA / SHIF amount (KES)', max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text='Leave blank to calculate 2.75% (min 300). Enter an amount (0 or more) to deduct exactly that.')
    nhif_amount = models.DecimalField('NHIF amount (KES)', max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text='For staff still paying NHIF (or arrears). Leave blank for none.')
    nssf_amount = models.DecimalField('NSSF amount (KES)', max_digits=12, decimal_places=2, null=True, blank=True,
                                      help_text='Leave blank to calculate 6%. Enter an amount (0 or more) to deduct exactly that.')
    apply_paye = models.BooleanField('PAYE', default=True)
    apply_nssf = models.BooleanField('NSSF', default=True)
    apply_shif = models.BooleanField('SHIF', default=True)
    apply_housing_levy = models.BooleanField('Housing levy', default=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['category', 'staff__full_name']

    def __str__(self):
        return f'{self.staff.full_name} ({self.get_category_display()})'


class PayComponent(TenantModel):
    """A recurring allowance or deduction for one person (house allowance, SACCO, loan, welfare…)."""
    KIND = [('ALLOWANCE', 'Allowance'), ('DEDUCTION', 'Deduction')]
    profile = models.ForeignKey(PayProfile, on_delete=models.CASCADE, related_name='components')
    kind = models.CharField(max_length=10, choices=KIND)
    name = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    taxable = models.BooleanField(default=True, help_text='Allowances only.')
    ends_after = models.DateField(null=True, blank=True, help_text='Optional: stop after this month (e.g. loan ends).')

    class Meta:
        ordering = ['kind', 'name']


class PayrollRun(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('APPROVED', 'Approved'), ('PAID', 'Paid')]
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=STATUS, default='DRAFT')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_on = models.DateField(null=True, blank=True)
    paid_from = models.CharField(max_length=8, default='BANK')
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['-year', '-month']
        constraints = [models.UniqueConstraint(fields=['school', 'year', 'month'], name='uq_payroll_run_month')]

    @property
    def label(self):
        import calendar
        return f'{calendar.month_name[self.month]} {self.year}'

    def __str__(self):
        return f'Payroll {self.label}'


class Payslip(TenantModel):
    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='payslips')
    profile = models.ForeignKey(PayProfile, on_delete=models.PROTECT, related_name='payslips')
    basic = models.DecimalField(max_digits=12, decimal_places=2)
    allowances = models.JSONField(default=list)            # [{name, amount, taxable}]
    other_deductions = models.JSONField(default=list)      # [{name, amount}]
    extra_allowances = models.JSONField(default=list, blank=True)   # one-off for this month
    extra_deductions = models.JSONField(default=list, blank=True)
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nssf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    shif = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhif = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    overrides = models.JSONField(default=dict, blank=True)      # this month only: {'paye': '0', 'shif': '500', 'nhif': '...', 'nssf': '...'}
    housing_levy = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    taxable_pay = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_before_relief = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    relief = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    paye = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    employer_nssf = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    employer_housing_levy = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        ordering = ['profile__category', 'profile__staff__full_name']
        constraints = [models.UniqueConstraint(fields=['school', 'run', 'profile'], name='uq_payslip_run_profile')]


class StaffLoan(TenantModel):
    """A staff loan, salary advance or SACCO deduction recovered through payroll in monthly instalments."""
    KIND = [('LOAN', 'School loan'), ('ADVANCE', 'Salary advance'), ('SACCO', 'SACCO / welfare'), ('OTHER', 'Other')]
    STATUS = [('ACTIVE', 'Active'), ('CLEARED', 'Cleared'), ('STOPPED', 'Stopped')]
    profile = models.ForeignKey(PayProfile, on_delete=models.PROTECT, related_name='loans')
    kind = models.CharField(max_length=8, choices=KIND, default='LOAN')
    description = models.CharField(max_length=120, blank=True)
    principal = models.DecimalField(max_digits=12, decimal_places=2)
    interest = models.DecimalField('Interest (total, KES)', max_digits=12, decimal_places=2, default=0)
    instalment = models.DecimalField('Monthly instalment', max_digits=12, decimal_places=2)
    start = models.DateField('First deduction month', help_text='Any date in the first month to deduct.')
    issued_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=STATUS, default='ACTIVE', db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.get_kind_display()}{": " + self.description if self.description else ""}'

    @property
    def total(self):
        return self.principal + self.interest

    @property
    def repaid(self):
        return sum((r.amount for r in self.repayments.all()), Decimal('0'))

    @property
    def balance(self):
        return max(self.total - self.repaid, Decimal('0'))

    def due_for(self, when):
        """Instalment due in the payroll month ending `when` (0 if not started, stopped or cleared)."""
        if self.status != 'ACTIVE' or self.start.replace(day=1) > when:
            return Decimal('0')
        return min(self.instalment, self.balance)


class LoanRepayment(TenantModel):
    SOURCE = [('PAYROLL', 'Payroll deduction'), ('CASH', 'Cash / bank repayment'), ('ADJUST', 'Adjustment / waiver')]
    loan = models.ForeignKey(StaffLoan, on_delete=models.CASCADE, related_name='repayments')
    date = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    source = models.CharField(max_length=8, choices=SOURCE, default='PAYROLL')
    run = models.ForeignKey(PayrollRun, on_delete=models.SET_NULL, null=True, blank=True, related_name='loan_repayments')
    note = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ['date', 'pk']
