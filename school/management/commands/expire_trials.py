from django.core.management.base import BaseCommand

from school.subscription import expire_trials


class Command(BaseCommand):
    help = 'Pause unpaid schools whose free trial has ended (status → awaiting payment). Run daily from cron.'

    def handle(self, *args, **opts):
        self.stdout.write(self.style.SUCCESS(f'{expire_trials(force=True)} school(s) moved to awaiting payment.'))
