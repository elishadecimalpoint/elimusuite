from decimal import Decimal

from django.db import migrations


def forwards(apps, schema_editor):
    Plan = apps.get_model('resources', 'MembershipPlan')
    if not Plan.objects.exists():
        for i, (name, days, price, hi) in enumerate([('24 hours', 1, '299', False), ('1 month', 30, '599', False),
                                                     ('6 months', 182, '949', True), ('1 year', 365, '1499', False)]):
            Plan.objects.create(name=name, days=days, price=Decimal(price), highlight=hi, order=i)
    # give the new permission to system roles that should upload school resources
    SchoolRole = apps.get_model('school', 'SchoolRole')
    for role in SchoolRole.objects.filter(is_system=True, code__in=['school-admin', 'principal', 'examination-officer']):
        perms = set(role.permissions or [])
        if 'resources.manage' not in perms:
            role.permissions = sorted(perms | {'resources.manage'})
            role.save(update_fields=['permissions'])


class Migration(migrations.Migration):
    dependencies = [('resources', '0001_initial'), ('school', '0010_unspent_grants_category')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
