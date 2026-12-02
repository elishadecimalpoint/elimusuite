"""Bursaries and sponsor billing.

* A school bursary / fee waiver is applied at once: it posts a fee receipt with method BURSARY (Dr Bursaries expense, Cr Fees receivable).
* An external award (CDF, county, NGO, church, company, well-wisher) is a pledge. The school sends the sponsor a statement; when the sponsor
  remits, the money is split across the learners' pledges and posted as SPONSOR receipts (Dr Bank, Cr Fees receivable)."""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, Term, Payment

Z = Decimal('0')


class Sponsor(TenantModel):
    KIND = [('SCHOOL', 'School bursary fund'), ('CDF', 'NG-CDF'), ('COUNTY', 'County government'), ('NATIONAL', 'National government / ministry'),
            ('NGO', 'NGO / foundation'), ('CHURCH', 'Church / faith-based'), ('CORPORATE', 'Company / bank'), ('INDIVIDUAL', 'Individual well-wisher'), ('OTHER', 'Other')]
    name = models.CharField(max_length=140)
    kind = models.CharField(max_length=10, choices=KIND, default='CDF')
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=200, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def internal(self):
        return self.kind == 'SCHOOL'


class BursaryAward(TenantModel):
    STATUS = [('PLEDGED', 'Pledged – awaiting sponsor'), ('PART', 'Part received'), ('PAID', 'Received / applied'), ('CANCELLED', 'Cancelled')]
    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='bursaries')
    sponsor = models.ForeignKey(Sponsor, on_delete=models.PROTECT, null=True, blank=True, related_name='awards',
                                help_text='Leave empty for a school bursary / fee waiver.')
    term = models.ForeignKey(Term, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    received = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=9, choices=STATUS, default='PLEDGED', db_index=True)
    reference = models.CharField('Award / cheque reference', max_length=80, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    awarded_on = models.DateField(default=timezone.localdate)
    awarded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    payments = models.ManyToManyField(Payment, blank=True, related_name='bursary_awards')

    class Meta:
        ordering = ['-awarded_on', '-pk']

    @property
    def internal(self):
        return self.sponsor is None or self.sponsor.internal

    @property
    def outstanding(self):
        return Z if self.status == 'CANCELLED' else max(self.amount - self.received, Z)

    @property
    def source(self):
        return self.sponsor.name if self.sponsor else 'School bursary'


class SponsorRemittance(TenantModel):
    METHOD = [('BANK', 'Bank transfer / EFT'), ('CHEQUE', 'Cheque'), ('MPESA', 'M-Pesa'), ('CASH', 'Cash')]
    sponsor = models.ForeignKey(Sponsor, on_delete=models.PROTECT, related_name='remittances')
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    method = models.CharField(max_length=7, choices=METHOD, default='BANK')
    reference = models.CharField('Cheque / transaction reference', max_length=80)
    applied = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    notes = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-date', '-pk']

    @property
    def unapplied(self):
        return max(self.amount - self.applied, Z)
