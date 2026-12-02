from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from school.models import (
    SchoolProfile, FeeCharge, Payment, Expense, PaymentVoucher,
    PettyCashTransaction, SupplierInvoice, CashbookAdjustment,
)
from school.tenant import set_current_school_id, reset_current_school_id
from school.gl_services import (
    post_fee_charge, post_payment, reverse_payment, post_expense,
    post_voucher_payment, post_petty_cash, post_supplier_invoice,
    post_cashbook_adjustment,
)


class Command(BaseCommand):
    help = 'Idempotently post historical finance records to the selected school general ledger.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Count records only; do not post journals.')
        parser.add_argument('--school-id', type=int, help='Limit processing to one school profile ID.')

    def handle(self, *args, **options):
        schools = SchoolProfile.objects.all().order_by('id')
        if options.get('school_id'):
            schools = schools.filter(pk=options['school_id'])
        else:
            schools = schools.filter(status='ACTIVE')
        if not schools.exists():
            raise CommandError('No matching school was found. Use --school-id with an existing school ID.')

        overall = {
            'fee assessments': 0, 'receipts': 0, 'reversals': 0, 'expenses': 0,
            'voucher payments': 0, 'petty cash': 0, 'supplier invoices': 0,
            'cashbook adjustments': 0,
        }
        for school in schools:
            token = set_current_school_id(school.pk)
            try:
                counts = {
                    'fee assessments': FeeCharge.objects.count(),
                    'receipts': Payment.objects.count(),
                    'reversals': Payment.objects.filter(status='REVERSED').count(),
                    'expenses': Expense.objects.count(),
                    'voucher payments': PaymentVoucher.objects.filter(status='PAID').count(),
                    'petty cash': PettyCashTransaction.objects.filter(approved=True).count(),
                    'supplier invoices': SupplierInvoice.objects.filter(status='POSTED').count(),
                    'cashbook adjustments': CashbookAdjustment.objects.filter(approved_by__isnull=False).count(),
                }
                if options['dry_run']:
                    self.stdout.write(f"{school.name} (ID {school.pk}): " + ', '.join(f'{n}={v}' for n, v in counts.items()))
                    continue
                with transaction.atomic():
                    for item in FeeCharge.objects.all().iterator():
                        post_fee_charge(item)
                    for item in Payment.objects.all().iterator():
                        post_payment(item)
                        if item.status == 'REVERSED':
                            reverse_payment(item)
                    for item in Expense.objects.all().iterator():
                        post_expense(item)
                    for item in PaymentVoucher.objects.filter(status='PAID').iterator():
                        post_voucher_payment(item)
                    for item in PettyCashTransaction.objects.filter(approved=True).iterator():
                        post_petty_cash(item)
                    for item in SupplierInvoice.objects.filter(status='POSTED').iterator():
                        post_supplier_invoice(item)
                    for item in CashbookAdjustment.objects.filter(approved_by__isnull=False).iterator():
                        post_cashbook_adjustment(item)
                self.stdout.write(self.style.SUCCESS(f"{school.name} (ID {school.pk}): general-ledger backfill completed."))
                for key, value in counts.items():
                    overall[key] += value
            finally:
                reset_current_school_id(token)
        if options['dry_run']:
            self.stdout.write(self.style.WARNING('Dry run complete. No journals were posted.'))
        else:
            self.stdout.write(self.style.SUCCESS('General-ledger backfill completed (idempotent).'))
            for key, value in overall.items():
                self.stdout.write(f'  {key}: {value} reviewed')
