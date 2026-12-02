from django.db import migrations

ADD = {
    'school-admin': ['gate.view', 'gate.manage', 'portfolio.view', 'portfolio.manage', 'backup.manage'],
    'principal': ['gate.view', 'portfolio.view', 'backup.manage'],
    'deputy-principal': ['gate.view', 'gate.manage', 'portfolio.view', 'portfolio.manage'],
    'dos': ['portfolio.view', 'portfolio.manage'],
    'teacher': ['gate.view', 'portfolio.view', 'portfolio.manage'],
    'examination-officer': ['portfolio.view'],
}
GATEKEEPER = ('Gate / security officer', ['dashboard.view', 'gate.view', 'gate.manage'])


def forwards(apps, schema_editor):
    SchoolRole = apps.get_model('school', 'SchoolRole')
    SchoolProfile = apps.get_model('school', 'SchoolProfile')
    for role in SchoolRole.objects.filter(is_system=True, code__in=ADD):
        perms = set(role.permissions or []) | set(ADD[role.code])
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])
    for school in SchoolProfile.objects.all():
        SchoolRole.objects.get_or_create(school=school, code='gatekeeper',
                                         defaults={'name': GATEKEEPER[0], 'permissions': GATEKEEPER[1], 'is_system': True})


class Migration(migrations.Migration):
    dependencies = [('safeguard', '0001_initial'), ('gate', '0001_initial'), ('portfolio', '0001_initial'), ('groups', '0002_role_permissions')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
