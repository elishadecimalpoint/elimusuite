"""Posting controls: no journal may be posted with a date inside a closed financial period."""
from django.db.models.signals import pre_save
from django.dispatch import receiver

from school.gl_services import LedgerPostingError
from school.models import JournalEntry


class PeriodClosedError(LedgerPostingError):
    pass


@receiver(pre_save, sender=JournalEntry, dispatch_uid='fintech_block_closed_period')
def block_closed_period(sender, instance, **kwargs):
    from .models import FinancialPeriod
    if instance.status not in ('POSTED', 'DRAFT') or not instance.entry_date or not instance.school_id:
        return
    if instance.pk:
        previous = JournalEntry.all_objects.filter(pk=instance.pk).values_list('status', flat=True).first()
        if previous == 'POSTED' and instance.status == 'POSTED':
            return  # metadata update of an already-posted entry
    closed = FinancialPeriod.all_objects.filter(school_id=instance.school_id, is_closed=True,
                                                start_date__lte=instance.entry_date, end_date__gte=instance.entry_date).first()
    if closed:
        raise PeriodClosedError(
            f'{closed.name} is closed for posting. Date the transaction in an open period or ask the bursar to reopen {closed.name}.')
