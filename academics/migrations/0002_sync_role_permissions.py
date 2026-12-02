from django.db import migrations


def forwards(apps, schema_editor):
    from school.access_control import ROLE_SPECS
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True):
        spec = ROLE_SPECS.get(role.code)
        if spec:
            merged = sorted(set(role.permissions or []) | set(spec[1]))
            if merged != sorted(role.permissions or []):
                role.permissions = merged
                role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('academics', '0001_initial'), ('school', '0007_schoolprofile_county_schoolprofile_head_teacher_name_and_more')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
