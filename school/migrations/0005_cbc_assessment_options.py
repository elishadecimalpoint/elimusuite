# CBC/CBE assessment types and an explicit one-score versus paper-scoring mode.
from django.db import migrations, models


def preserve_existing_paper_assessments(apps, schema_editor):
    Examination = apps.get_model('school', 'Examination')
    PaperMark = apps.get_model('school', 'PaperMark')
    db_alias = schema_editor.connection.alias
    exam_ids = PaperMark.objects.using(db_alias).values_list('examination_id', flat=True).distinct()
    Examination.objects.using(db_alias).filter(pk__in=exam_ids).update(scoring_mode='PAPERS')


class Migration(migrations.Migration):
    dependencies = [('school', '0004_subject_papers')]

    operations = [
        migrations.AddField(
            model_name='examination',
            name='assessment_type',
            field=models.CharField(
                choices=[
                    ('CAT', 'Continuous Assessment Task / Test'),
                    ('SBA', 'School-Based Assessment'),
                    ('SUMMATIVE', 'Summative Assessment'),
                    ('PRACTICAL', 'Practical / Performance Task'),
                    ('PROJECT', 'Project / Portfolio'),
                    ('OBSERVATION', 'Observation / Checklist'),
                    ('ORAL', 'Oral / Presentation'),
                    ('OTHER', 'Other Competency-Based Assessment'),
                ], default='SUMMATIVE', help_text='Choose the school-based CBE assessment activity.', max_length=20),
        ),
        migrations.AddField(
            model_name='examination',
            name='scoring_mode',
            field=models.CharField(
                choices=[
                    ('OVERALL', 'One overall score per subject'),
                    ('PAPERS', 'Paper-by-paper scores with optional ratios'),
                ], default='OVERALL', help_text='Use one score for ordinary assessments, or paper-by-paper scoring when papers are configured for subjects.', max_length=12),
        ),
        migrations.RunPython(preserve_existing_paper_assessments, migrations.RunPython.noop),
    ]
