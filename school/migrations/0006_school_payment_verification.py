from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [
        ('school', '0005_cbc_assessment_options'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name='schoolprofile', name='payment_status',
            field=models.CharField(choices=[('UNVERIFIED', 'Payment not verified'), ('VERIFIED', 'Payment verified')], db_index=True, default='UNVERIFIED', max_length=12),
        ),
        migrations.AddField(
            model_name='schoolprofile', name='payment_reference',
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name='schoolprofile', name='payment_verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='schoolprofile', name='payment_verified_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='verified_school_payments', to=settings.AUTH_USER_MODEL),
        ),
    ]
