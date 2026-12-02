from django.db import migrations

ADD = {
    'school-admin': ['boarding.view', 'boarding.manage', 'discipline.view', 'discipline.manage', 'health.view', 'health.manage', 'clubs.view',
                     'clubs.manage', 'stores.view', 'stores.manage', 'bursaries.view', 'bursaries.manage', 'feereminders.manage'],
    'principal': ['boarding.view', 'discipline.view', 'discipline.manage', 'health.view', 'clubs.view', 'stores.view', 'bursaries.view',
                  'bursaries.manage', 'feereminders.manage'],
    'bursar': ['boarding.view', 'stores.view', 'stores.manage', 'bursaries.view', 'bursaries.manage', 'feereminders.manage'],
    'deputy-principal': ['boarding.view', 'boarding.manage', 'discipline.view', 'discipline.manage', 'health.view', 'health.manage',
                         'clubs.view', 'clubs.manage', 'stores.view'],
    'dos': ['discipline.view', 'clubs.view', 'clubs.manage'],
    'teacher': ['discipline.view', 'discipline.manage', 'clubs.view'],
    'examination-officer': ['clubs.view'],
}


def forwards(apps, schema_editor):
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=ADD):
        perms = set(role.permissions or []) | set(ADD[role.code])
        if sorted(perms) != sorted(role.permissions or []):
            role.permissions = sorted(perms)
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('groups', '0001_initial'), ('payroll', '0004_payprofile_bank_code_payprofile_branch_code_and_more'), ('school', '0018_lesson_week')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
