from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('school', '0032_transport_map_points'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='FeeStructureReversal',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('structure_name', models.CharField(max_length=140)),
                ('class_name', models.CharField(max_length=60)),
                ('academic_year_name', models.CharField(max_length=30)),
                ('term_name', models.CharField(max_length=30)),
                ('reason', models.TextField()),
                ('charges_reversed', models.PositiveIntegerField(default=0)),
                ('amount_reversed', models.DecimalField(decimal_places=2, default=0, max_digits=14)),
                ('reversed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('school', models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.CASCADE, related_name='school_feestructurereversal_records', to='school.schoolprofile')),
            ],
            options={'ordering': ['-created_at']},
        ),
    ]
