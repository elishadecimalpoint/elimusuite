from decimal import Decimal

from django.db import migrations

NEW = {'EE1': 85, 'EE2': 73, 'ME1': 61, 'ME2': 50, 'AE1': 37, 'AE2': 25, 'BE1': 13, 'BE2': 0}


def forwards(apps, schema_editor):
    """Apply the CBC scale (EE1 85–100 … BE2 0–12) to the built-in CBC schemes."""
    Scheme = apps.get_model('analytics', 'GradingScheme')
    for scheme in Scheme.objects.filter(preset='CBE'):
        if scheme.name.startswith('CBE 8-level'):
            scheme.name = 'CBC'
            scheme.save(update_fields=['name'])
        for band in scheme.bands.all():
            if band.grade in NEW:
                band.minimum = Decimal(NEW[band.grade])
                band.save(update_fields=['minimum'])


class Migration(migrations.Migration):
    dependencies = [('analytics', '0003_analysis_roles')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
