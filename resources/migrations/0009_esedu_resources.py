from django.db import migrations, models


def apply(apps, schema_editor):
    Settings = apps.get_model('resources', 'LibrarySettings')
    Settings.objects.update(library_name='Esedu Resources', free_membership=False, free_for_school_staff=True)
    Plan = apps.get_model('resources', 'MembershipPlan')
    Plan.objects.update(active=False)
    for order, (name, days, price) in enumerate([('1 day', 1, 25), ('1 month', 30, 200), ('6 months', 182, 600), ('1 year', 365, 1000)]):
        Plan.objects.create(name=name, days=days, price=price, order=order, active=True)


class Migration(migrations.Migration):
    dependencies = [('resources', '0008_remove_kcse')]
    operations = [
        migrations.AlterField('librarysettings', 'library_name', models.CharField(default='Esedu Resources', max_length=80)),
        migrations.AlterField('librarysettings', 'free_membership', models.BooleanField(default=False, help_text='Anyone who creates a free account can download every collection. Untick to charge membership plans again.', verbose_name='Resources are free for registered members')),
        migrations.RunPython(apply, migrations.RunPython.noop),
    ]
