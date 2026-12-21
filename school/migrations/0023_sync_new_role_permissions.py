from django.db import migrations


def forwards(apps, schema_editor):
    """Give existing schools' untouched system roles the new permissions (vehicles, badges, families, appraisals, learning, data protection).
    Additive only: nothing is ever removed from a role an administrator has edited."""
    from school.access_control import ROLE_SPECS
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True):
        spec = ROLE_SPECS.get(role.code)
        if not spec:
            continue
        merged = sorted(set(role.permissions or []) | set(spec[1]))
        if merged != sorted(role.permissions or []):
            role.permissions = merged
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('school', '0022_kra_optional_help')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
