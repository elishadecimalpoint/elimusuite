from django.core.management.base import BaseCommand

from resources.models import ResourceFile
from aiquestions.extract import index_file


class Command(BaseCommand):
    help = 'Read the text of resource-library files (curriculum designs, notes) so the AI question generator can use them.'

    def add_arguments(self, parser):
        parser.add_argument('--force', action='store_true')

    def handle(self, *args, **opts):
        n = ok = 0
        for rf in ResourceFile.objects.exclude(file='').filter(collection__rtype__in=['CURRICULUM', 'NOTES', 'BOOKLET', 'TOPICAL', 'GUIDE', 'POWERPOINT', 'SCHEME']):
            st = index_file(rf, force=opts['force'])
            n += 1
            ok += st.status == 'OK'
        self.stdout.write(self.style.SUCCESS(f'{ok} of {n} files indexed.'))
