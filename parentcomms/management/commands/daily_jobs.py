from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = ('Scheduled housekeeping. "morning" (9 am): fee reminders and gate absence alerts. "nightly": school backups. '
            'With no --only, everything runs.')

    def add_arguments(self, parser):
        parser.add_argument('--only', choices=['morning', 'nightly', 'promotion'], help='Run just one group of jobs.')

    def handle(self, *args, **opts):
        only = opts.get('only')
        if only in (None, 'morning'):
            call_command('send_fee_reminders', stdout=self.stdout)
            from gate.services import run_scheduled as absence_alerts
            res = absence_alerts(stdout=self.stdout)
            self.stdout.write(f'Absence alerts: {len(res)} school(s) checked.')
            from schoolplus.automation import run_all_schools
            self.stdout.write(f'Automations: {run_all_schools()} message(s) sent.')
        if only == 'promotion':
            from school.annual_promotion import run_annual_promotions
            result = run_annual_promotions()
            self.stdout.write(f"Annual promotion: {result['status']} — {result.get('schools_checked', 0)} school(s) checked.")
            if result.get('errors'):
                raise RuntimeError(f"Annual promotion errors: {result['errors']}")
        if only in (None, 'nightly'):
            from safeguard.backups import run_nightly
            res = run_nightly(stdout=self.stdout)
            self.stdout.write(f'Backups: {len(res)} school(s).')
            from safeguard.throttle import prune
            self.stdout.write(f'Expired rate-limit counters removed: {prune()}.')
