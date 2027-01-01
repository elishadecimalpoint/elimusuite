"""Budgets, financial periods (posting locks), M-Pesa Daraja integration and bank statement imports."""
import base64
import hashlib
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel, LedgerAccount, AcademicYear, Student, Payment, BankAccount


# ------------------------------------------------------------------ secrets at rest
def _fernet():
    from cryptography.fernet import Fernet
    key = getattr(settings, 'FIELD_ENCRYPTION_KEY', '') or settings.SECRET_KEY
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def encrypt(value):
    return _fernet().encrypt(value.encode()).decode() if value else ''


def decrypt(value):
    if not value:
        return ''
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return ''


# ------------------------------------------------------------------ periods & budgets
class FinancialPeriod(TenantModel):
    name = models.CharField(max_length=40, help_text='e.g. FY 2028 or January 2028')
    start_date = models.DateField()
    end_date = models.DateField()
    is_closed = models.BooleanField(default=False, help_text='Closed periods reject new or reversing postings dated inside them.')
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-start_date']

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date must be after the start date.'})

    def __str__(self):
        return self.name


class Budget(TenantModel):
    STATUS = [('DRAFT', 'Draft'), ('APPROVED', 'Approved (board)'), ('REVISED', 'Revised')]
    name = models.CharField(max_length=120)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=10, choices=STATUS, default='DRAFT')
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-start_date']

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'End date must be after the start date.'})

    def __str__(self):
        return self.name


class BudgetLine(TenantModel):
    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name='lines')
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name='budget_lines')
    original_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'), validators=[MinValueValidator(Decimal('0'))])
    final_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal('0'))],
                                       help_text='Revised budget; leave empty if unchanged.')
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['account__code']
        constraints = [models.UniqueConstraint(fields=['budget', 'account'], name='uq_budget_line_account')]

    def clean(self):
        if self.account_id and self.account.account_type not in ('INCOME', 'EXPENSE'):
            raise ValidationError({'account': 'Budget lines are for income and expense accounts.'})

    @property
    def amount(self):
        return self.final_amount if self.final_amount is not None else self.original_amount


# ------------------------------------------------------------------ M-Pesa (Safaricom Daraja)
class MpesaConfig(TenantModel):
    ENV = [('sandbox', 'Sandbox (testing)'), ('production', 'Production (live)')]
    TYPE = [('PAYBILL', 'Paybill'), ('TILL', 'Buy Goods (Till)')]
    environment = models.CharField(max_length=12, choices=ENV, default='sandbox')
    shortcode = models.CharField(max_length=12, help_text='Paybill or till number')
    shortcode_type = models.CharField(max_length=8, choices=TYPE, default='PAYBILL')
    transport_shortcode = models.CharField('Transport paybill / till', max_length=12, blank=True,
                                           help_text='Leave blank if transport uses the same paybill: parents then enter T- before the admission number.')
    others_shortcode = models.CharField('Others paybill / till', max_length=12, blank=True,
                                        help_text='Leave blank if Others uses the same paybill: parents then enter O- before the admission number.')
    store_number = models.CharField(max_length=12, blank=True, help_text='Till only: the store / head-office number used for STK push')
    consumer_key_enc = models.TextField(blank=True)
    consumer_secret_enc = models.TextField(blank=True)
    passkey_enc = models.TextField(blank=True)
    callback_token = models.CharField(max_length=48, unique=True, default=secrets.token_urlsafe, editable=False)
    stk_enabled = models.BooleanField(default=True, help_text='Allow parents and the bursar to send STK push prompts.')
    auto_receipt = models.BooleanField(default=True, help_text='Create receipts automatically when the account number matches an admission number.')
    urls_registered_at = models.DateTimeField(null=True, blank=True)
    active = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school'], name='uq_mpesa_config_school')]

    def set_secret(self, field, value):
        if value:
            setattr(self, f'{field}_enc', encrypt(value))

    def get_secret(self, field):
        return decrypt(getattr(self, f'{field}_enc'))

    @property
    def is_configured(self):
        return bool(self.shortcode and self.consumer_key_enc and self.consumer_secret_enc)


class MpesaTransaction(TenantModel):
    STATUS = [('RECEIPTED', 'Receipted'), ('UNMATCHED', 'Needs matching'), ('IGNORED', 'Ignored'), ('DUPLICATE', 'Duplicate')]
    SOURCE = [('C2B', 'Paybill / till (C2B)'), ('STK', 'STK push'), ('MANUAL', 'Entered manually'), ('STATEMENT', 'Statement import')]
    trans_id = models.CharField('M-Pesa receipt', max_length=30)
    source = models.CharField(max_length=10, choices=SOURCE, default='C2B')
    trans_time = models.DateTimeField(default=timezone.now)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    msisdn = models.CharField(max_length=20, blank=True)
    payer_name = models.CharField(max_length=120, blank=True)
    bill_ref = models.CharField('Account number entered', max_length=60, blank=True)
    shortcode = models.CharField(max_length=12, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='UNMATCHED', db_index=True)
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='mpesa_transactions')
    payment = models.OneToOneField(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name='mpesa_transaction')
    raw = models.JSONField(default=dict, blank=True)
    matched_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-trans_time']
        constraints = [models.UniqueConstraint(fields=['school', 'trans_id'], name='uq_mpesa_trans_id')]

    def __str__(self):
        return f'{self.trans_id} KSh {self.amount}'


class StkPushRequest(TenantModel):
    STATUS = [('PENDING', 'Waiting for customer'), ('SUCCESS', 'Paid'), ('FAILED', 'Failed / cancelled'), ('ERROR', 'Could not send')]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='stk_requests')
    phone = models.CharField(max_length=15)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('1'))])
    fund = models.CharField(max_length=10, choices=[('FEES', 'School fees'), ('TRANSPORT', 'Transport'), ('OTHERS', 'Others')], default='FEES', db_index=True)
    merchant_request_id = models.CharField(max_length=60, blank=True)
    checkout_request_id = models.CharField(max_length=60, blank=True, db_index=True)
    status = models.CharField(max_length=10, choices=STATUS, default='PENDING', db_index=True)
    result_code = models.CharField(max_length=10, blank=True)
    result_desc = models.CharField(max_length=255, blank=True)
    mpesa_receipt = models.CharField(max_length=30, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    transaction = models.ForeignKey(MpesaTransaction, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-created_at']


class BankStatementImport(TenantModel):
    account = models.ForeignKey(BankAccount, on_delete=models.PROTECT, related_name='imports')
    file_name = models.CharField(max_length=200)
    imported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    lines_created = models.PositiveIntegerField(default=0)
    lines_skipped = models.PositiveIntegerField(default=0)
    auto_matched = models.PositiveIntegerField(default=0)
    period_from = models.DateField(null=True, blank=True)
    period_to = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


# ------------------------------------------------------------------ IPSAS reporting set-up & registers
DEFAULT_POLICIES = """1. Basis of preparation
The financial statements have been prepared in accordance with International Public Sector Accounting Standards (IPSAS) on the accrual basis, as prescribed by the Public Sector Accounting Standards Board (PSASB) of Kenya, and comply with the Public Finance Management Act, 2012. They are presented in Kenya Shillings (KES) and prepared on the historical cost basis unless otherwise stated.

2. Revenue from non-exchange transactions (IPSAS 23)
Government capitation grants, bursaries and donations are recognised as revenue when the school gains control of the resources and any conditions are met. Grants received with unmet conditions are recognised as a liability (unspent conditional grants) until the conditions are satisfied.

3. Revenue from exchange transactions (IPSAS 9)
School fees and other charges are recognised as revenue in the period to which they relate, when the learner is billed. Fees received before they are due are recognised as fees received in advance (a liability).

4. Property, plant and equipment (IPSAS 17)
Property, plant and equipment are stated at cost less accumulated depreciation and impairment. Land is not depreciated. Depreciation is charged on a straight-line basis over the estimated useful lives of the assets. Assets received at no cost are recognised at fair value at the date of acquisition. Gains and losses on disposal are recognised in surplus or deficit.

5. Receivables and impairment
Fee receivables are measured at the amount billed less an allowance for impairment, estimated using the age of outstanding balances and past collection experience.

6. Inventories (IPSAS 12)
Inventories such as food, stationery and consumables are measured at the lower of cost and current replacement cost.

7. Budget information (IPSAS 24)
The annual budget is approved by the Board of Management and prepared on the same accrual basis and classification as the financial statements; there are no basis, timing or entity differences unless disclosed.

8. Cash and cash equivalents
Cash and cash equivalents comprise cash on hand, bank balances and M-Pesa collection account balances."""

DEFAULT_RESPONSIBILITY = """The Board of Management and the Principal are responsible for the preparation and presentation of the school's financial statements, which give a true and fair view of the state of affairs of the school, in accordance with IPSAS and the Public Finance Management Act, 2012. This includes maintaining adequate financial records and internal controls, safeguarding the school's assets, and selecting and applying appropriate accounting policies. The Board accepts responsibility for these financial statements."""


class ReportingSettings(TenantModel):
    MONTHS = [(i, m) for i, m in enumerate(['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September',
                                            'October', 'November', 'December'], start=1)]
    financial_year_start_month = models.PositiveSmallIntegerField(choices=MONTHS, default=7,
                                                                  help_text='PSASB: public secondary schools report 1 July – 30 June.')
    entity_type = models.CharField(max_length=80, default='Public Secondary School')
    principal_name = models.CharField('Principal / Accounting Officer', max_length=120, blank=True)
    board_chair_name = models.CharField('Chair, Board of Management', max_length=120, blank=True)
    bursar_name = models.CharField(max_length=120, blank=True)
    bankers = models.TextField(blank=True)
    auditors = models.CharField(max_length=200, default='Auditor-General, Office of the Auditor-General')
    accounting_policies = models.TextField(default=DEFAULT_POLICIES)
    management_responsibility = models.TextField(default=DEFAULT_RESPONSIBILITY)
    impairment_0_30 = models.DecimalField('Impairment % 0–30 days', max_digits=5, decimal_places=2, default=Decimal('0'))
    impairment_31_90 = models.DecimalField('Impairment % 31–90 days', max_digits=5, decimal_places=2, default=Decimal('5'))
    impairment_91_180 = models.DecimalField('Impairment % 91–180 days', max_digits=5, decimal_places=2, default=Decimal('25'))
    impairment_over_180 = models.DecimalField('Impairment % over 180 days', max_digits=5, decimal_places=2, default=Decimal('50'))

    class Meta:
        constraints = [models.UniqueConstraint(fields=['school'], name='uq_reporting_settings_school')]

    def fiscal_year(self, on_date):
        from datetime import date as _date
        m = self.financial_year_start_month
        start_year = on_date.year if on_date.month >= m else on_date.year - 1
        start = _date(start_year, m, 1)
        end = _date(start_year + 1, m, 1) - timezone.timedelta(days=1) if m != 1 else _date(start_year, 12, 31)
        return start, end


class FixedAsset(TenantModel):
    CATEGORY = [('LAND', 'Land'), ('BUILDINGS', 'Buildings and structures'), ('FURNITURE', 'Furniture and fittings'),
                ('ICT', 'ICT equipment'), ('VEHICLES', 'Motor vehicles'), ('EQUIPMENT', 'Plant, lab and other equipment'), ('BOOKS', 'Library books')]
    DEFAULT_LIFE = {'LAND': 0, 'BUILDINGS': 40, 'FURNITURE': 8, 'ICT': 3, 'VEHICLES': 4, 'EQUIPMENT': 8, 'BOOKS': 5}
    ACCOUNT = {'LAND': '1505', 'BUILDINGS': '1510', 'FURNITURE': '1520', 'ICT': '1530', 'VEHICLES': '1540', 'EQUIPMENT': '1550', 'BOOKS': '1560'}
    FUNDING = [('BANK', 'Paid from bank'), ('PAYABLE', 'On credit (owed to supplier)'), ('DONATED', 'Donated / transferred in (IPSAS 23)'),
               ('OPENING', 'Opening balance (asset already owned)'), ('POSTED', 'Already posted via supplier invoice / voucher')]
    tag = models.CharField('Asset tag', max_length=30)
    description = models.CharField(max_length=200)
    category = models.CharField(max_length=12, choices=CATEGORY)
    location = models.CharField(max_length=100, blank=True)
    acquisition_date = models.DateField()
    cost = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    residual_value = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    useful_life_years = models.PositiveSmallIntegerField(help_text='0 = not depreciated (e.g. land)')
    funding = models.CharField(max_length=8, choices=FUNDING, default='BANK')
    supplier = models.CharField(max_length=160, blank=True)
    reference = models.CharField(max_length=80, blank=True)
    accumulated_depreciation = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    depreciated_to = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, default='IN_USE', choices=[('IN_USE', 'In use'), ('DISPOSED', 'Disposed'), ('WRITTEN_OFF', 'Written off')])
    disposal_date = models.DateField(null=True, blank=True)
    disposal_proceeds = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['category', 'tag']
        constraints = [models.UniqueConstraint(fields=['school', 'tag'], name='uq_fixed_asset_tag')]

    def __str__(self):
        return f'{self.tag} {self.description}'

    @property
    def net_book_value(self):
        return self.cost - self.accumulated_depreciation

    def clean(self):
        if self.residual_value and self.residual_value >= self.cost:
            raise ValidationError({'residual_value': 'Residual value must be less than cost.'})


class DepreciationRun(TenantModel):
    run_date = models.DateField(help_text='Depreciate all assets up to this date.')
    total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0'))
    journal_reference = models.CharField(max_length=60, blank=True)
    run_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta:
        ordering = ['-run_date']


class DepreciationLine(TenantModel):
    run = models.ForeignKey(DepreciationRun, on_delete=models.CASCADE, related_name='lines')
    asset = models.ForeignKey(FixedAsset, on_delete=models.PROTECT, related_name='depreciation_lines')
    period_from = models.DateField()
    period_to = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)


class GrantReceipt(TenantModel):
    GRANTOR = [('CAPITATION', 'Government capitation (FDSE / FPE / JSS)'), ('INFRASTRUCTURE', 'Government infrastructure grant'),
               ('BURSARY', 'Bursary (county / NG-CDF / other)'), ('DONOR', 'Donor / sponsor'), ('OTHER', 'Other grant')]
    date = models.DateField(default=timezone.localdate)
    grantor_type = models.CharField(max_length=16, choices=GRANTOR, default='CAPITATION')
    grantor = models.CharField(max_length=160, help_text='e.g. Ministry of Education')
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    received_into = models.CharField(max_length=6, default='BANK', choices=[('BANK', 'Bank'), ('MPESA', 'M-Pesa'), ('CASH', 'Cash')])
    reference = models.CharField(max_length=80, blank=True)
    conditional = models.BooleanField(default=False, help_text='Tick if the grant has conditions not yet met (recognised as a liability until met).')
    conditions = models.TextField(blank=True)
    recognised_on = models.DateField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta:
        ordering = ['-date']


class BankChannel(TenantModel):
    """A school bank account parents can pay into, optionally connected to the bank's API for instant receipts."""
    BANKS = [('KCB', 'KCB Bank'), ('EQUITY', 'Equity Bank'), ('COOP', 'Co-operative Bank'), ('NCBA', 'NCBA Bank'), ('ABSA', 'Absa Bank Kenya'),
             ('STANBIC', 'Stanbic Bank'), ('DTB', 'Diamond Trust Bank'), ('FAMILY', 'Family Bank'), ('IM', 'I&M Bank'), ('NATIONAL', 'National Bank'),
             ('OTHER', 'Other bank')]
    API = {'KCB': 'KCB Buni', 'EQUITY': 'Equity Jenga', 'COOP': 'Co-op Bank Connect', 'NCBA': 'NCBA API', 'ABSA': 'Absa API',
           'STANBIC': 'Stanbic API', 'DTB': 'DTB API', 'FAMILY': 'Family Bank API', 'IM': 'I&M API', 'NATIONAL': 'National Bank API', 'OTHER': 'Bank API'}
    ENV = [('sandbox', 'Sandbox (testing)'), ('production', 'Production (live)')]
    bank = models.CharField(max_length=10, choices=BANKS)
    account_name = models.CharField(max_length=120)
    account_number = models.CharField(max_length=40)
    branch = models.CharField(max_length=80, blank=True)
    paybill = models.CharField('Bank paybill (M-Pesa to bank)', max_length=12, blank=True, help_text="The bank's own M-Pesa paybill, if parents can pay from M-Pesa into this account.")
    kcb_bill_account = models.CharField('KCB bill account identifier', max_length=20, blank=True,
                                        help_text='KCB Paybill 522533 category identifier; configure 8074935 for fees or 8074997 for transport.')
    parent_instructions = models.CharField(max_length=200, blank=True, help_text='e.g. "Use account 0123456789#ADMISSION NO". Leave blank for the default.')
    purpose = models.CharField('Account is for', max_length=10, choices=[('FEES', 'School fees'), ('TRANSPORT', 'Transport'), ('OTHERS', 'Others')], default='FEES')
    show_to_parents = models.BooleanField(default=True)
    api_enabled = models.BooleanField('Receive instant payment notifications from the bank (IPN)', default=False)
    environment = models.CharField(max_length=12, choices=ENV, default='sandbox')
    merchant_code = models.CharField('Merchant / organisation code', max_length=60, blank=True)
    consumer_key_enc = models.TextField(blank=True)
    consumer_secret_enc = models.TextField(blank=True)
    api_key_enc = models.TextField(blank=True)
    ipn_secret_enc = models.TextField(blank=True)
    ipn_token = models.CharField(max_length=48, unique=True, default=secrets.token_urlsafe, editable=False)
    auto_receipt = models.BooleanField(default=True, help_text='Create receipts automatically when the reference matches an admission number.')
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['bank', 'account_number']

    def __str__(self):
        return f'{self.get_bank_display()} {self.account_number}'

    def set_secret(self, field, value):
        if value:
            setattr(self, f'{field}_enc', encrypt(value))

    def get_secret(self, field):
        return decrypt(getattr(self, f'{field}_enc'))

    @property
    def api_name(self):
        return self.API.get(self.bank, 'Bank API')

    @property
    def instructions(self):
        if self.parent_instructions:
            return self.parent_instructions
        if self.paybill:
            return f'M-Pesa Paybill {self.paybill}, account {self.account_number}#ADMISSION NUMBER'
        return f'Deposit to {self.account_number} ({self.account_name}) and write the admission number as the reference'


class BankTransaction(TenantModel):
    STATUS = [('RECEIPTED', 'Receipted'), ('UNMATCHED', 'Needs matching'), ('IGNORED', 'Ignored'), ('DUPLICATE', 'Duplicate')]
    channel = models.ForeignKey(BankChannel, on_delete=models.SET_NULL, null=True, related_name='transactions')
    reference = models.CharField('Bank reference', max_length=60)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    trans_time = models.DateTimeField(default=timezone.now)
    payer_name = models.CharField(max_length=120, blank=True)
    payer_phone = models.CharField(max_length=20, blank=True)
    bill_ref = models.CharField('Reference entered by payer', max_length=80, blank=True)
    mode = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='UNMATCHED', db_index=True)
    student = models.ForeignKey(Student, on_delete=models.SET_NULL, null=True, blank=True, related_name='bank_transactions')
    payment = models.OneToOneField(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name='bank_transaction')
    raw = models.JSONField(default=dict, blank=True)
    note = models.CharField(max_length=255, blank=True)
    matched_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-trans_time']
        constraints = [models.UniqueConstraint(fields=['school', 'reference'], name='uq_bank_txn_reference')]
