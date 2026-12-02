# Subject paper ratios and paper-by-paper assessment scores.
import decimal
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('school', '0003_school_registry_rbac_transport')]

    operations = [
        migrations.CreateModel(
            name='SubjectPaper',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('name', models.CharField(max_length=60)),
                ('maximum_marks', models.PositiveSmallIntegerField(default=100, help_text='Highest raw mark possible for this paper.', validators=[django.core.validators.MinValueValidator(1)])),
                ('ratio', models.DecimalField(decimal_places=2, default=decimal.Decimal('1.00'), help_text='Weight of this paper when calculating the subject score.', max_digits=6, validators=[django.core.validators.MinValueValidator(decimal.Decimal('0.01'))])),
                ('school', models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.CASCADE, related_name='%(app_label)s_%(class)s_records', to='school.schoolprofile')),
                ('subject', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='papers', to='school.subject')),
            ],
            options={'ordering': ['subject__name', 'name']},
        ),
        migrations.AddConstraint(
            model_name='subjectpaper',
            constraint=models.UniqueConstraint(fields=('school', 'subject', 'name'), name='uq_subject_paper_school_name'),
        ),
        migrations.CreateModel(
            name='PaperMark',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('score', models.DecimalField(decimal_places=2, max_digits=7, validators=[django.core.validators.MinValueValidator(decimal.Decimal('0'))])),
                ('remarks', models.CharField(blank=True, max_length=255)),
                ('examination', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='paper_marks', to='school.examination')),
                ('school', models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.CASCADE, related_name='%(app_label)s_%(class)s_records', to='school.schoolprofile')),
                ('student', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='paper_marks', to='school.student')),
                ('subject_paper', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='marks', to='school.subjectpaper')),
                ('teacher', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='school.staffmember')),
            ],
            options={'ordering': ['student_id', 'subject_paper__name']},
        ),
        migrations.AddConstraint(
            model_name='papermark',
            constraint=models.UniqueConstraint(fields=('school', 'examination', 'student', 'subject_paper'), name='uq_papermark_school_exam_student_paper'),
        ),
    ]
