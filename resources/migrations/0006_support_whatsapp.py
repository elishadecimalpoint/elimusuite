from django.db import migrations


def set_whatsapp(apps, schema_editor):
    LS = apps.get_model('resources', 'LibrarySettings')
    for s in LS.objects.all():
        if not (getattr(s, 'whatsapp', '') or '').strip():
            s.whatsapp = '+254728907096'
            s.save(update_fields=['whatsapp'])


class Migration(migrations.Migration):
    dependencies = [('resources', '0005_free_membership')]
    operations = [migrations.RunPython(set_whatsapp, migrations.RunPython.noop)]
