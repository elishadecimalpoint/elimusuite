from django.db import migrations


def forwards(apps, schema_editor):
    """Rename the Phase-2 report-card permissions (reports.* clashed with "View school reports")."""
    from school.access_control import ROLE_SPECS
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True):
        perms = set(role.permissions or [])
        perms -= {'reports.edit', 'reports.publish'}
        if role.code == 'teacher':
            perms.discard('reports.view')  # teachers never had "View school reports"
        spec = ROLE_SPECS.get(role.code)
        if spec:
            perms |= set(spec[1])
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('academics', '0002_sync_role_permissions')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
