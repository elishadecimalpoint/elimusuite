from django.db import migrations

ROLES = ['school-admin', 'principal', 'deputy-principal', 'dos', 'examination-officer']


def forwards(apps, schema_editor):
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=ROLES):
        perms = set(role.permissions or []) | {'teachers.register'}
        if role.code == 'deputy-principal':
            perms.add('timetable.manage')
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('resources', '0003_staff_free_access'), ('analytics', '0006_appoint_permission')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
