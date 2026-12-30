from django.db import migrations


def forwards(apps, schema_editor):
    """Give existing schools' untouched system roles the new permissions. Additive only: nothing is ever removed from a role."""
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
    dependencies = [('schoolplus', '0001_initial'), ('school', '0025_final_grade_and_alumni')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
