from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Daily housekeeping run by the cron job: scheduled fee reminders (and future scheduled tasks).'

    def handle(self, *args, **opts):
        call_command('send_fee_reminders', stdout=self.stdout)
