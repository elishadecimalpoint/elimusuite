from datetime import date

from django.core.management.base import BaseCommand

from parentcomms.reminders import run_scheduled


class Command(BaseCommand):
    help = 'Send scheduled fee-balance reminders (last day of the month by default). Safe to run every day; sends once per month per school.'

    def add_arguments(self, parser):
        parser.add_argument('--force', action='store_true', help='Send today even if it is not the scheduled day (still once per month).')
        parser.add_argument('--date', help='Pretend today is YYYY-MM-DD (testing).')

    def handle(self, *args, **opts):
        today = date.fromisoformat(opts['date']) if opts.get('date') else None
        res = run_scheduled(today, opts['force'], self.stdout)
        self.stdout.write(self.style.SUCCESS(f'Fee reminders: {len(res)} school(s) sent.'))
