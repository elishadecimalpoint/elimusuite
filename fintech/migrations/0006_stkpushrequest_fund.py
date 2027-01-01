# Generated for KCB payment fund classification.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('fintech', '0005_mpesaconfig_others_shortcode_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='stkpushrequest',
            name='fund',
            field=models.CharField(
                choices=[('FEES', 'School fees'), ('TRANSPORT', 'Transport'), ('OTHERS', 'Others')],
                db_index=True,
                default='FEES',
                max_length=10,
            ),
        ),
    ]
