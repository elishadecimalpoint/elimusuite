from django.core.management.base import BaseCommand, CommandError
from school.models import LedgerAccount, SchoolProfile
from school.tenant import set_current_school_id, reset_current_school_id

ACCOUNTS = [
    ('1000', 'Cash on hand', 'ASSET'),
    ('1010', 'Bank current account', 'ASSET'),
    ('1020', 'M-Pesa collection account', 'ASSET'),
    ('1100', 'School fees receivable', 'ASSET'),
    ('1200', 'Prepayments and deposits', 'ASSET'),
    ('2000', 'Suppliers payable', 'LIABILITY'),
    ('2100', 'Fees received in advance', 'LIABILITY'),
    ('3000', 'Accumulated school funds', 'EQUITY'),
    ('4000', 'Tuition and school fees income', 'INCOME'),
    ('4100', 'Other school income', 'INCOME'),
    ('5000', 'Staff costs and salaries', 'EXPENSE'),
    ('5100', 'Teaching and learning materials', 'EXPENSE'),
    ('5200', 'Utilities', 'EXPENSE'),
    ('5300', 'Repairs and maintenance', 'EXPENSE'),
    ('5400', 'Library and ICT resources', 'EXPENSE'),
    ('5500', 'Transport expenses', 'EXPENSE'),
    ('5600', 'Administration expenses', 'EXPENSE'),
]


class Command(BaseCommand):
    help = 'Create a starter chart of accounts for each selected ElimuSuite school.'

    def add_arguments(self, parser):
        parser.add_argument('--school-id', type=int, help='Limit this operation to one school profile ID.')

    def handle(self, *args, **options):
        schools = SchoolProfile.objects.all().order_by('id')
        if options.get('school_id'):
            schools = schools.filter(pk=options['school_id'])
        else:
            schools = schools.filter(status='ACTIVE')
        if not schools.exists():
            raise CommandError('No matching school was found. Use --school-id with an existing school ID.')

        total_created = 0
        for school in schools:
            token = set_current_school_id(school.pk)
            try:
                created = 0
                for code, name, kind in ACCOUNTS:
                    _, was_created = LedgerAccount.objects.get_or_create(
                        code=code,
                        defaults={
                            'name': name,
                            'account_type': kind,
                            'system_account': True,
                            'active': True,
                        },
                    )
                    created += int(was_created)
                total_created += created
                self.stdout.write(f'{school.name} (ID {school.pk}): {created} account(s) added.')
            finally:
                reset_current_school_id(token)
        self.stdout.write(self.style.SUCCESS(
            f'Starter chart ready; {total_created} account(s) added across {schools.count()} school(s). Existing account codes were preserved.'
        ))
