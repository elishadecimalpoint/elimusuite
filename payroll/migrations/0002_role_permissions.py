from django.db import migrations

ADD = {
    'school-admin': ['payroll.view', 'payroll.manage', 'payroll.approve', 'parents.message', 'classlists.export', 'aiquestions.use'],
    'principal': ['payroll.view', 'payroll.approve', 'parents.message', 'classlists.export', 'aiquestions.use'],
    'bursar': ['payroll.view', 'payroll.manage', 'parents.message', 'classlists.export'],
    'examination-officer': ['parents.message', 'classlists.export', 'aiquestions.use'],
    'teacher': ['aiquestions.use'],
    'deputy-principal': ['payroll.view', 'parents.message', 'classlists.export', 'aiquestions.use'],
    'dos': ['parents.message', 'classlists.export', 'aiquestions.use'],
}


def forwards(apps, schema_editor):
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=ADD):
        perms = set(role.permissions or []) | set(ADD[role.code])
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('payroll', '0001_initial'), ('resources', '0004_teacher_register_permission')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
