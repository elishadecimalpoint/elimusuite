import importlib

from django.db import migrations


def forwards(apps, schema_editor):
    """Same additive sync as 0002, for the permissions added since (homework, exam targets, approvals inbox)."""
    importlib.import_module('schoolplus.migrations.0002_sync_role_permissions').forwards(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('schoolplus', '0003_homework_and_targets')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
