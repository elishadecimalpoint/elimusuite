from django.db import migrations


def forwards(apps, schema_editor):
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=['school-admin', 'principal']):
        perms = set(role.permissions or [])
        if 'analytics.appoint' not in perms:
            role.permissions = sorted(perms | {'analytics.appoint'})
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('analytics', '0005_class_paper_rules')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
