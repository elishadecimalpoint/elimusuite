from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('resources', '0009_esedu_resources')]
    operations = [
        # existing school uploads stay private; new ones are shared by default
        migrations.AddField('collection', 'shared', models.BooleanField(default=False, verbose_name='Share with all schools')),
        migrations.AlterField('collection', 'shared', models.BooleanField(default=True, verbose_name='Share with all schools')),
    ]
