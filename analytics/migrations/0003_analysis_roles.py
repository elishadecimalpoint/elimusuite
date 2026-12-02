from django.db import migrations


def forwards(apps, schema_editor):
    from school.access_control import ROLE_SPECS
    School = apps.get_model('school', 'SchoolProfile')
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for school in School.objects.all():
        for code in ('deputy-principal', 'dos'):
            name, perms = ROLE_SPECS[code]
            SchoolRole.objects.get_or_create(school=school, code=code, defaults={'name': name, 'permissions': perms, 'is_system': True})
    for role in SchoolRole.objects.filter(is_system=True, code__in=['school-admin', 'principal', 'examination-officer']):
        perms = set(role.permissions or []) | {'analytics.view', 'analytics.manage'}
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('analytics', '0002_exam_comparison'), ('school', '0011_exam_series')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
