from django.db import migrations


def add_ict(apps, schema_editor):
    School = apps.get_model('school', 'SchoolProfile')
    Role = apps.get_model('school', 'SchoolRole')
    for school in School.objects.all():
        Role.objects.get_or_create(school=school, code='ict', defaults={
            'name': 'ICT Officer', 'permissions': ['dashboard.view', 'academic.view', 'subjects.manage'], 'is_system': True})


class Migration(migrations.Migration):
    dependencies = [('school', '0030_subject_category_department')]
    operations = [migrations.RunPython(add_ict, migrations.RunPython.noop)]
