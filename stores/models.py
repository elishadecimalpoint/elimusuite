"""Stores & inventory: items, a bin card of receipts / issues / returns / adjustments, weighted average cost and reorder alerts."""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel

Q2 = Decimal('0.01')


class StoreItem(TenantModel):
    CATEGORY = [('FOOD', 'Food & kitchen'), ('STATIONERY', 'Stationery'), ('CLEANING', 'Cleaning & sanitation'), ('LAB', 'Laboratory'),
                ('SPORTS', 'Sports & games'), ('UNIFORM', 'Uniform'), ('MAINTENANCE', 'Maintenance & tools'), ('FUEL', 'Fuel & gas'),
                ('MEDICAL', 'Sick bay / first aid'), ('OTHER', 'Other')]
    code = models.CharField(max_length=20, blank=True)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=12, choices=CATEGORY, default='OTHER')
    unit = models.CharField(max_length=20, default='pcs', help_text='kg, bags, litres, reams, pcs …')
    reorder_level = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    quantity = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    avg_cost = models.DecimalField('Average unit cost', max_digits=12, decimal_places=2, default=0)
    location = models.CharField('Store / shelf', max_length=60, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['category', 'name']

    def __str__(self):
        return f'{self.name} ({self.unit})'

    @property
    def value(self):
        return (self.quantity * self.avg_cost).quantize(Q2)

    @property
    def low(self):
        return self.reorder_level > 0 and self.quantity <= self.reorder_level


class StockMovement(TenantModel):
    KIND = [('RECEIPT', 'Receipt (in)'), ('ISSUE', 'Issue (out)'), ('RETURN', 'Return to store'), ('ADJUST', 'Stock-take adjustment')]
    item = models.ForeignKey(StoreItem, on_delete=models.PROTECT, related_name='movements')
    date = models.DateField(default=timezone.localdate)
    kind = models.CharField(max_length=7, choices=KIND)
    quantity = models.DecimalField(max_digits=14, decimal_places=2, help_text='For adjustments, use a negative number to reduce stock.')
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    supplier = models.CharField(max_length=120, blank=True)
    issued_to = models.CharField('Issued to / department', max_length=120, blank=True)
    reference = models.CharField('Reference (LPO, delivery note, S11/S13)', max_length=60, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    balance_after = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-date', '-pk']

    @property
    def signed_qty(self):
        return -self.quantity if self.kind == 'ISSUE' else self.quantity

    @property
    def value(self):
        return (abs(self.quantity) * self.unit_cost).quantize(Q2)
