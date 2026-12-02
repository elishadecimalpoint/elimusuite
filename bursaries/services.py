from decimal import Decimal

from django.db import transaction

from school.models import Payment, AuditEvent
from .models import BursaryAward, Z


def record_payment(*, student, term, amount, method, reference, notes, user, date=None):
    """Post a fee receipt exactly as the cashier screen does: receipt number, ledger journal, allocation to oldest charges."""
    from school.finance_views import make_receipt_number, allocate_payment_oldest_first
    from school.gl_services import post_payment
    kw = {'payment_date': date} if date else {}
    p = Payment.objects.create(student=student, term=term, amount=amount, method=method, reference=reference[:100], notes=notes,
                               receipt_number=make_receipt_number(), received_by=user, **kw)
    post_payment(p, user)
    allocate_payment_oldest_first(p)
    return p


@transaction.atomic
def apply_internal(award, user):
    p = record_payment(student=award.student, term=award.term, amount=award.amount, method='BURSARY', reference=award.reference or f'BURSARY-{award.pk}',
                       notes=f'School bursary / fee waiver{": " + award.notes if award.notes else ""}', user=user, date=award.awarded_on)
    award.payments.add(p)
    award.received, award.status = award.amount, 'PAID'
    award.save(update_fields=['received', 'status', 'updated_at'])
    AuditEvent.objects.create(user=user, action='BURSARY', model_name='BursaryAward', object_reference=str(award.pk), details=f'{award.student} KES {award.amount}')
    return p


@transaction.atomic
def apply_remittance(rem, user, award_ids=None):
    """Spread a sponsor's remittance across its open pledges (oldest first, or the ones picked). Returns the receipts created."""
    awards = BursaryAward.objects.select_for_update().filter(sponsor=rem.sponsor, status__in=['PLEDGED', 'PART']).select_related('student', 'term').order_by('awarded_on', 'pk')
    if award_ids:
        awards = awards.filter(pk__in=award_ids)
    left = rem.unapplied
    made = []
    for a in awards:
        if left <= Z:
            break
        part = min(a.outstanding, left)
        if part <= Z:
            continue
        p = record_payment(student=a.student, term=a.term, amount=part, method='SPONSOR', reference=rem.reference,
                           notes=f'{rem.sponsor.name} remittance {rem.reference}', user=user, date=rem.date)
        a.payments.add(p)
        a.received += part
        a.status = 'PAID' if a.received >= a.amount else 'PART'
        a.save(update_fields=['received', 'status', 'updated_at'])
        left -= part
        made.append(p)
    rem.applied = rem.amount - left
    rem.save(update_fields=['applied', 'updated_at'])
    AuditEvent.objects.create(user=user, action='SPONSOR_REMITTANCE', model_name='SponsorRemittance', object_reference=rem.reference,
                              details=f'{rem.sponsor.name}: KES {rem.amount}, applied {rem.applied} to {len(made)} learner(s)')
    return made
