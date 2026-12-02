"""Boarding: hostels (dormitories), rooms and beds, learner allocations, and exeat / leave-out passes."""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from school.models import TenantModel, Student, StaffMember


class Hostel(TenantModel):
    GENDER = [('M', 'Boys'), ('F', 'Girls'), ('MIXED', 'Mixed')]
    name = models.CharField(max_length=80)
    gender = models.CharField(max_length=6, choices=GENDER, default='M')
    patron = models.ForeignKey(StaffMember, on_delete=models.SET_NULL, null=True, blank=True, related_name='hostels',
                               help_text='Housemaster / matron in charge.')
    term_fee = models.DecimalField('Boarding fee per term (KES)', max_digits=10, decimal_places=2, null=True, blank=True,
                                   validators=[MinValueValidator(0)], help_text='Optional. Used by "Bill boarding fee" for the current term.')
    notes = models.CharField(max_length=200, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def capacity(self):
        return sum(r.beds for r in self.rooms.all())


class Room(TenantModel):
    hostel = models.ForeignKey(Hostel, on_delete=models.CASCADE, related_name='rooms')
    name = models.CharField('Room / cubicle', max_length=40)
    beds = models.PositiveSmallIntegerField(default=8, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ['hostel__name', 'name']

    def __str__(self):
        return f'{self.hostel.name} · {self.name}'


class Allocation(TenantModel):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='hostel_allocations')
    hostel = models.ForeignKey(Hostel, on_delete=models.PROTECT, related_name='allocations')
    room = models.ForeignKey(Room, on_delete=models.SET_NULL, null=True, blank=True, related_name='allocations')
    bed = models.CharField('Bed number', max_length=10, blank=True)
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=True, db_index=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['hostel__name', 'room__name', 'bed']

    def __str__(self):
        return f'{self.student} → {self.hostel}'


class Exeat(TenantModel):
    KIND = [('EXEAT', 'Exeat / weekend out'), ('HALF_TERM', 'Half term'), ('MEDICAL', 'Medical'), ('FAMILY', 'Family matter'),
            ('FEES', 'Sent home – fees'), ('DISCIPLINE', 'Sent home – discipline'), ('OTHER', 'Other')]
    STATUS = [('REQUESTED', 'Requested'), ('APPROVED', 'Approved'), ('OUT', 'Out of school'), ('RETURNED', 'Returned'), ('REJECTED', 'Rejected')]
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='exeats')
    kind = models.CharField(max_length=12, choices=KIND, default='EXEAT')
    reason = models.CharField(max_length=200)
    leave_at = models.DateTimeField('Leaves on')
    return_by = models.DateTimeField('Returns by')
    picked_by = models.CharField('Picked by', max_length=120, blank=True)
    picked_by_phone = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=STATUS, default='REQUESTED', db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    out_at = models.DateTimeField(null=True, blank=True)
    returned_at = models.DateTimeField(null=True, blank=True)
    gate_code = models.CharField(max_length=8, blank=True)

    class Meta:
        ordering = ['-leave_at']

    @property
    def overdue(self):
        return self.status == 'OUT' and self.return_by and timezone.now() > self.return_by

    @property
    def returned_late(self):
        return self.status == 'RETURNED' and self.returned_at and self.returned_at > self.return_by
