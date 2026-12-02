"""Demo data for v4.0 modules at ElimuAcademy: payroll, transport route charges, bank accounts, a parent message, AI questions."""
import calendar
from decimal import Decimal
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from school.models import SchoolProfile, StaffMember, Student, Stream, ClassLevel, Subject, TransportRoute, Guardian
from school.tenant import set_current_school_id, reset_current_school_id

SUPPORT = [('Alice Chebet', 'Cook', 16000, []), ('Joseph Kiprono', 'Watchman', 15000, []), ('Faith Atieno', 'Secretary', 28000, [('ALLOWANCE', 'House allowance', 3000)]),
           ('Daniel Rotich', 'Driver', 24000, [('ALLOWANCE', 'Trip allowance', 2500)]), ('Beatrice Moraa', 'Matron', 18000, []),
           ('Kevin Langat', 'Lab technician', 26000, [('DEDUCTION', 'Welfare', 500)])]
BOM = [('Lilian Wambui', 'BOM Mathematics teacher', 45000, [('ALLOWANCE', 'House allowance', 5000), ('DEDUCTION', 'SACCO', 3000)]),
       ('Brian Otieno', 'BOM Kiswahili teacher', 38000, [('ALLOWANCE', 'Commuter allowance', 2000)])]
ROUTES = [('Litein', 120, 'Litein town, Kapkatet'), ('Kericho', 150, 'Kericho CBD, Brooke'), ('Bomet Road', 100, 'Silibwet, Mogogosiek')]
DESIGN = """## Strand 2.0: Mixtures, Elements and Compounds
Sub strand 2.1: Separation of mixtures
Specific learning outcomes
By the end of the sub strand, the learner should be able to:
a) identify methods of separating mixtures in daily life,
b) describe how filtration is used to separate an insoluble solid from a liquid,
c) explain the importance of separating mixtures in the community.
Suggested learning experiences: learners carry out filtration, evaporation, decantation and sublimation using locally available materials.
A mixture is a combination of two or more substances that are not chemically combined.
Filtration is the method used to separate an insoluble solid from a liquid using a filter paper.
Evaporation is the process of heating a solution to remove the solvent and leave the solute.
Decantation is pouring off a liquid and leaving the solid that has settled at the bottom.
Sublimation is the change of a solid directly into a gas without becoming a liquid.
Crystallisation is the process of forming pure solid crystals from a saturated solution.
## Strand 3.0: Living Things and their Environment
Sub strand 3.1: The human digestive system
By the end of the sub strand, the learner should be able to:
a) identify parts of the human digestive system,
b) describe the functions of the parts of the digestive system,
c) explain how to care for the digestive system.
Digestion is the breakdown of large food particles into small soluble molecules that can be absorbed.
The stomach is a muscular bag that churns food and secretes gastric juice.
"""


def _docx():
    import docx
    d = docx.Document()
    d.add_heading('Integrated Science Grade 7 — Curriculum design (extract)', level=1)
    for line in DESIGN.splitlines():
        if line.startswith('## '):
            d.add_heading(line[3:], level=2)
        elif line.strip():
            d.add_paragraph(line)
    b = BytesIO()
    d.save(b)
    return b.getvalue()


class Command(BaseCommand):
    help = 'Add demo data for payroll, transport charges, bank accounts, parent messages and AI questions to ElimuAcademy.'

    def handle(self, *args, **opts):
        school = SchoolProfile.objects.filter(name='ElimuAcademy').first()
        if not school:
            raise CommandError('Run seed_demo first.')
        token = set_current_school_id(school.pk)
        try:
            self.payroll()
            self.transport()
            self.banks()
            self.parent_message(school)
            self.ai(school)
        finally:
            reset_current_school_id(token)
        self.stdout.write(self.style.SUCCESS('v4.0 demo data ready.'))

    def payroll(self):
        from payroll.models import PayProfile, PayComponent, PayrollRun, Payslip, PayrollSettings
        from payroll.calc import compute
        from payroll.views import _snapshot
        if PayProfile.objects.exists():
            return
        n = 700
        for group, cat in ((SUPPORT, 'SUPPORT'), (BOM, 'BOM')):
            for name, role, basic, comps in group:
                n += 1
                st = StaffMember.objects.create(full_name=name, staff_number=f'BOM{n}' if cat == 'BOM' else f'SUP{n}', role=role, phone=f'+2547110{n}')
                p = PayProfile.objects.create(staff=st, category=cat, designation=role, basic_salary=Decimal(basic), kra_pin=f'A00{n}123X',
                                              nssf_number=f'NS{n}', shif_number=f'SHA{n}', payment_method='MPESA' if basic < 20000 else 'BANK',
                                              bank_name='' if basic < 20000 else 'Equity Bank', account_number='' if basic < 20000 else f'0{n}55501',
                                              mpesa_phone=f'+2547110{n}' if basic < 20000 else '')
                for kind, cname, amt in comps:
                    PayComponent.objects.create(profile=p, kind=kind, name=cname, amount=Decimal(amt))
        s = PayrollSettings.load()
        today = timezone.localdate()
        prev = (today.replace(day=1) - timezone.timedelta(days=1))
        for y, m, status in ((prev.year, prev.month, 'PAID'), (today.year, today.month, 'DRAFT')):
            run = PayrollRun.objects.create(year=y, month=m, status=status, paid_on=prev if status == 'PAID' else None)
            when = timezone.datetime(y, m, calendar.monthrange(y, m)[1]).date()
            for p in PayProfile.objects.prefetch_related('components'):
                slip = Payslip(run=run, profile=p)
                _snapshot(slip, when)
                compute(slip, s)
                slip.save()

    def transport(self):
        from transport import services
        g7 = ClassLevel.objects.filter(name='Grade 7').first()
        if not g7 or TransportRoute.objects.filter(name='Litein', one_way_charge__isnull=False).exists():
            return
        routes = []
        for i, (name, charge, points) in enumerate(ROUTES):
            r = TransportRoute.objects.filter(name=name).first() or TransportRoute(code=f'R{i + 1:02d}', name=name)
            r.one_way_charge, r.pickup_points, r.active = Decimal(charge), points, True
            r.save()
            routes.append(r)
        for i, s in enumerate(Student.objects.filter(class_level=g7).order_by('admission_number')[:12]):
            services.set_student_transport(s, routes[i % 3], 'MORNING' if i % 5 == 4 else 'TWO_WAY')

    def banks(self):
        from fintech.models import BankChannel
        if BankChannel.objects.exists():
            return
        BankChannel.objects.create(bank='EQUITY', account_name='ElimuAcademy Fees Account', account_number='0170299xxxx', branch='Kericho',
                                   api_enabled=True, merchant_code='DEMO-JENGA')
        BankChannel.objects.create(bank='KCB', account_name='ElimuAcademy Development', account_number='1102xxxx', branch='Litein')

    def parent_message(self, school):
        from parentcomms.models import ParentNotice, NoticeRecipient, NoticeTag
        from parentcomms import services
        from academics.models import ClassTeacher
        if ParentNotice.objects.exists():
            return
        g7 = ClassLevel.objects.filter(name='Grade 7').first()
        blue = Stream.objects.filter(class_level=g7, name='Blue').first()
        if blue and not ClassTeacher.objects.filter(stream=blue).exists():
            t = StaffMember.objects.filter(full_name='Lilian Wambui').first()
            if t:
                ClassTeacher.objects.create(stream=blue, teacher=t)
        for s in Student.objects.filter(class_level=g7, guardians__isnull=True)[:19]:
            g = Guardian.objects.create(full_name=f'Parent of {s.first_name} {s.last_name}', phone=f'+2547200{s.pk:05d}'[:13])
            s.guardians.add(g)
        n = ParentNotice(title='Grade 7 Academic Day', include_info=True,
                         info_text='You are invited to the Grade 7 Academic Day to discuss your child\'s progress with the teachers.',
                         event_date=timezone.make_aware(timezone.datetime(2028, 2, 24, 9, 0)), venue='School hall', include_fees=True,
                         fees_note='Kindly clear the balance before the meeting.', scope='CLASS', class_level=g7, by_sms=True, by_portal=True, tag_staff=True)
        n.save()
        students = list(services.students_for(n))
        msgs = list(services.compose(n, school, students))
        for g, s, body in msgs:
            NoticeRecipient.objects.create(notice=n, guardian=g, student=s, phone=g.phone, body=body)
        for t in services.staff_to_tag(n, school, students):
            NoticeTag.objects.create(notice=n, user=t['user'], staff=t['staff'], name=t['name'], reason=t['reason'][:160])
        n.recipients_count = len(msgs)
        n.save(update_fields=['recipients_count'])

    def ai(self, school):
        from resources.models import Collection, ResourceFile
        from aiquestions.extract import index_file
        from aiquestions.generator import retrieve, offline_generate
        from aiquestions.models import QuestionSet
        g7 = ClassLevel.objects.filter(name='Grade 7').first()
        sci = Subject.objects.filter(name__icontains='Integrated Science').first() or Subject.objects.filter(name__icontains='Science').first()
        if not (g7 and sci) or QuestionSet.objects.exists():
            return
        col, _ = Collection.objects.get_or_create(school=school, rtype='CURRICULUM', level='G7', subject=sci.name,
                                                  defaults={'title': f'ElimuAcademy — Curriculum designs Grade 7 {sci.name}', 'access': 'MEMBERS'})
        rf = ResourceFile(collection=col, title='Integrated Science Grade 7 curriculum design (extract)', subject=sci.name, kind='NOTES')
        data = _docx()
        rf.file.save('isc-g7-design.docx', ContentFile(data), save=False)
        rf.size = len(data)
        rf.save()
        index_file(rf, force=True)
        ex = retrieve([rf], 'separation of mixtures filtration evaporation')
        qs = offline_generate(ex, count=10, kinds=['SINGLE', 'SHORT', 'TRUE_FALSE', 'ESSAY'], seed=4)
        q = QuestionSet.objects.create(title=f'{sci.name} Grade 7: Separation of mixtures', subject=sci, class_level=g7, topic='Separation of mixtures',
                                       kinds=['SINGLE', 'SHORT', 'TRUE_FALSE', 'ESSAY'], provider='offline', questions=qs, excerpts=ex)
        q.sources.add(rf)
