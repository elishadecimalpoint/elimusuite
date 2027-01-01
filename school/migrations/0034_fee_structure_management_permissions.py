from django.db import migrations


def forwards(apps, schema_editor):
    grants = {
        'school-admin': {'fees.create', 'fees.modify', 'fees.reverse'},
        'principal': {'fees.create', 'fees.modify', 'fees.reverse'},
        'bursar': {'fees.create', 'fees.modify', 'fees.reverse'},
    }
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=grants):
        merged = sorted(set(role.permissions or []) | grants[role.code])
        if merged != sorted(role.permissions or []):
            role.permissions = merged
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('school', '0033_fee_structure_reversal')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
