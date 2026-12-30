from django.db import migrations


def forwards(apps, schema_editor):
    """Give existing schools' standard roles the fee structure permissions. Only these are added."""
    grant = {'school-admin': {'fees.create'}, 'principal': {'fees.create'}, 'bursar': {'fees.create', 'fees.modify'}}
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=grant):
        role.permissions = sorted(set(role.permissions or []) | grant[role.code])
        role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('school', '0027_feecharge_structure_feestructureline_optional_and_more')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
