from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('school', '0029_alter_payment_fund')]
    operations = [
        migrations.AddField('subject', 'is_compulsory', models.BooleanField(default=True, help_text='Untick for an optional subject.', verbose_name='Compulsory subject')),
        migrations.AddField('subject', 'department', models.CharField(choices=[('SCIENCE', 'Science'), ('ARTS', 'Arts'), ('TECHNICAL', 'Technical'), ('OTHER', 'Others')], default='OTHER', max_length=10)),
    ]
