# Add a category-specific KCB bill account identifier to each bank channel.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('fintech', '0006_stkpushrequest_fund'),
    ]

    operations = [
        migrations.AddField(
            model_name='bankchannel',
            name='kcb_bill_account',
            field=models.CharField(blank=True, help_text='KCB Paybill 522533 category identifier; configure 8074935 for fees or 8074997 for transport.', max_length=20, verbose_name='KCB bill account identifier'),
        ),
    ]
