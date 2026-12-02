"""Demo data for v4.2 at ElimuAcademy: hostels & exeats, discipline / health / clubs, stores, bursaries & sponsors, fee reminders,
staff loans, a school group, a substitute-teacher day and a two-week timetable."""
import random
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from school.models import SchoolProfile, Student, StaffMember, Term, FeeCharge
from school.tenant import set_current_school_id, reset_current_school_id


class Command(BaseCommand):
    help = 'Seed demo data for the v4.2 modules (ElimuAcademy).'

    def add_arguments(self, parser):
        parser.add_argument('--school', default='ElimuAcademy')

    def handle(self, *a, **o):
        school = SchoolProfile.objects.filter(name=o['school']).first()
        if not school:
            raise CommandError('School not found')
        rnd = random.Random(42)
        owner = User.objects.filter(is_superuser=True).first()
        t = set_current_school_id(school.pk)
        try:
            self._seed(school, rnd, owner)
        finally:
            reset_current_school_id(t)
        self.stdout.write(self.style.SUCCESS('v4.2 demo data ready.'))

    def _seed(self, school, rnd, owner):
        from boarding.models import Hostel, Room, Allocation, Exeat
        from welfare.models import DisciplineCase, HealthProfile, SickBayVisit, Club, ClubMember, ClubActivity
        from stores.models import StoreItem
        from stores.services import record
        from bursaries.models import Sponsor, BursaryAward, SponsorRemittance
        from bursaries import services as bs
        from parentcomms.models import FeeReminderSettings
        from parentcomms import reminders
        from payroll.models import PayProfile, StaffLoan
        from groups.models import SchoolGroup
        students = list(Student.objects.filter(status='ACTIVE').order_by('pk'))
        staff = list(StaffMember.objects.filter(active=True).order_by('pk'))
        now, today = timezone.now(), timezone.localdate()
        term = Term.objects.filter(is_current=True).first() or Term.objects.order_by('-start_date').first()
        # ---- boarding
        if not Hostel.objects.exists():
            specs = [('Kilimanjaro', 'M', 'A', 8), ('Elgon', 'M', 'B', 6), ('Mara', 'F', 'C', 8), ('Tana', 'F', 'D', 6)]
            for name, g, prefix, n in specs:
                h = Hostel.objects.create(name=name, gender=g, term_fee=Decimal('9500'), patron=rnd.choice(staff) if staff else None)
                for i in range(1, n + 1):
                    Room.objects.create(hostel=h, name=f'{prefix}{i}', beds=6)
            for s in students[: int(len(students) * 0.6)]:
                hs = [h for h in Hostel.objects.all() if h.gender == (s.gender if s.gender in ('M', 'F') else 'M')]
                if not hs:
                    continue
                h = rnd.choice(hs)
                rooms = [r for r in h.rooms.all() if r.allocations.filter(active=True).count() < r.beds]
                if rooms:
                    r = rnd.choice(rooms)
                    Allocation.objects.create(student=s, hostel=h, room=r, bed=str(r.allocations.filter(active=True).count() + 1), start_date=term.start_date if term else today)
            boarders = [a.student for a in Allocation.objects.filter(active=True)[:12]]
            reasons = [('EXEAT', 'Weekend out'), ('MEDICAL', 'Dental appointment'), ('FAMILY', 'Family wedding'), ('FEES', 'Fee balance')]
            for i, s in enumerate(boarders):
                kind, why = reasons[i % 4]
                st = ['REQUESTED', 'APPROVED', 'OUT', 'RETURNED'][i % 4]
                leave = now - timedelta(days=(3 if st in ('OUT', 'RETURNED') else -1), hours=i)
                ex = Exeat.objects.create(student=s, kind=kind, reason=why, leave_at=leave, return_by=leave + timedelta(days=2 if i != 2 else 1),
                                          picked_by=f'{s.last_name} (parent)', status=st, gate_code='A1B2C3' if st != 'REQUESTED' else '', approved_by=owner if st != 'REQUESTED' else None)
                if st in ('OUT', 'RETURNED'):
                    ex.out_at = leave
                if st == 'RETURNED':
                    ex.returned_at = leave + timedelta(days=1, hours=20)
                ex.save()
        # ---- discipline / health / clubs
        if not DisciplineCase.objects.exists():
            cats = ['LATENESS', 'UNIFORM', 'PHONE', 'DISRESPECT', 'OUT_OF_BOUNDS', 'CHEATING', 'FIGHTING']
            for i, s in enumerate(rnd.sample(students, min(14, len(students)))):
                c = cats[i % len(cats)]
                DisciplineCase.objects.create(student=s, date=today - timedelta(days=rnd.randint(0, 40)), category=c, severity='MAJOR' if c in ('FIGHTING', 'CHEATING') else rnd.choice(['MINOR', 'MODERATE']),
                                              description=f'{dict(DisciplineCase.CATEGORY)[c]} reported by the teacher on duty.', action=rnd.choice(['WARNING', 'COUNSELLING', 'PUNISHMENT', 'PARENT', '']),
                                              status='CLOSED' if i % 3 == 0 else 'OPEN', reported_by=owner, parent_notified_at=now if i % 2 else None,
                                              follow_up=today + timedelta(days=rnd.randint(-3, 10)) if i % 3 else None)
            for s, (al, cond, med) in zip(rnd.sample(students, min(6, len(students))), [('Penicillin', '', ''), ('', 'Asthma', 'Salbutamol inhaler'), ('Peanuts', '', ''),
                                                                                      ('', 'Sickle cell', 'Folic acid'), ('Sulfa drugs', 'Epilepsy', 'Carbamazepine'), ('', '', '')]):
                HealthProfile.objects.create(student=s, blood_group=rnd.choice(['O+', 'A+', 'B+', 'AB+']), allergies=al, conditions=cond, medication=med,
                                             emergency_contact=f'{s.last_name} (parent)', emergency_phone='0722 000 111')
            complaints = [('Headache', 'Paracetamol', 'CLASS'), ('Stomach ache', 'ORS, rest', 'REST'), ('Fever 38.6°C', 'Paracetamol, parent called', 'HOME'),
                          ('Cut on knee (games)', 'Cleaned and dressed', 'CLASS'), ('Malaria symptoms', 'Referred to Litein hospital', 'REFERRED')]
            for i in range(12):
                c, tr, out = complaints[i % len(complaints)]
                SickBayVisit.objects.create(student=rnd.choice(students), visited_at=now - timedelta(days=rnd.randint(0, 14), hours=rnd.randint(0, 6)), complaint=c, treatment=tr,
                                            outcome=out, temperature=Decimal('38.6') if 'Fever' in c else Decimal('36.8'), attended_by=owner, parent_notified=out in ('HOME', 'REFERRED'))
            for name, kind in [('Science & Engineering Club', 'CLUB'), ('Debating Society', 'SOCIETY'), ('Football', 'SPORT'), ('Scouts', 'MOVEMENT'), ('Journalism Club', 'CLUB'),
                               ('Christian Union', 'SOCIETY'), ('Drama & Music', 'CLUB')]:
                club = Club.objects.create(name=name, kind=kind, patron=rnd.choice(staff) if staff else None, meeting=rnd.choice(['Wednesdays 4:00 pm', 'Fridays 3:30 pm', 'Saturdays 9:00 am']))
                for j, s in enumerate(rnd.sample(students, min(rnd.randint(8, 18), len(students)))):
                    ClubMember.objects.get_or_create(club=club, student=s, defaults={'role': ['CHAIR', 'SECRETARY', 'TREASURER'][j] if j < 3 else 'MEMBER'})
                for k in range(3):
                    ClubActivity.objects.create(club=club, date=today - timedelta(days=7 * k + 2), title=['Weekly meeting', 'Inter-school contest prep', 'Guest speaker'][k], attendance=rnd.randint(8, 18))
        # ---- stores
        if not StoreItem.objects.exists():
            items = [('Maize', 'FOOD', 'bags (90kg)', 10, 30, 4200), ('Beans', 'FOOD', 'bags (90kg)', 6, 14, 9800), ('Rice', 'FOOD', 'bags (50kg)', 4, 9, 6500),
                     ('Cooking oil', 'FOOD', 'jerrycans (20L)', 5, 7, 5200), ('Sugar', 'FOOD', 'bags (50kg)', 3, 2, 7600), ('Exercise books 96pg', 'STATIONERY', 'cartons', 5, 22, 2600),
                     ('Chalk (white)', 'STATIONERY', 'boxes', 20, 64, 180), ('Printing paper A4', 'STATIONERY', 'reams', 15, 11, 650), ('Liquid soap', 'CLEANING', 'jerrycans (20L)', 4, 9, 1500),
                     ('Toilet paper', 'CLEANING', 'bales', 6, 18, 1200), ('Firewood', 'FUEL', 'lorries', 1, 3, 18000), ('Footballs', 'SPORTS', 'pcs', 4, 6, 1800),
                     ('Hydrochloric acid', 'LAB', 'litres', 5, 12, 950), ('Paracetamol 500mg', 'MEDICAL', 'packets', 10, 25, 120)]
            for name, cat, unit, reorder, qty, cost in items:
                it = StoreItem.objects.create(name=name, category=cat, unit=unit, reorder_level=Decimal(reorder), location='Main store')
                record(it, 'RECEIPT', qty + rnd.randint(2, 10), cost, owner, date=today - timedelta(days=40), supplier='Kericho Wholesalers', reference=f'DN-{rnd.randint(1000, 9999)}', notes='Opening stock')
                for _ in range(rnd.randint(1, 3)):
                    try:
                        record(it, 'ISSUE', rnd.randint(1, 3), None, owner, date=today - timedelta(days=rnd.randint(1, 30)), issued_to=rnd.choice(['Kitchen', 'Science dept', 'Games dept', 'Office']), reference=f'S13-{rnd.randint(100, 999)}')
                    except Exception:
                        pass
                if it.quantity > qty:
                    try:
                        record(it, 'ISSUE', it.quantity - qty, None, owner, date=today - timedelta(days=1), issued_to='Kitchen')
                    except Exception:
                        pass
        # ---- bursaries & sponsors
        if term and not Sponsor.objects.exists():
            school_fund = Sponsor.objects.create(name='School Bursary Fund', kind='SCHOOL')
            sponsors = [Sponsor.objects.create(name=n, kind=k, contact_person=c, phone=p) for n, k, c, p in [
                ('Belgut NG-CDF', 'CDF', 'Fund Account Manager', '0720 111 222'), ('Kericho County Bursary', 'COUNTY', 'Education Officer', '0733 222 333'),
                ('Equity Wings to Fly', 'CORPORATE', 'Scholarships desk', '0763 000 000'), ('AIC Litein Church', 'CHURCH', 'Rev. Kirui', '0711 444 555')]]
            debtors = [s for s in students if FeeCharge.objects.filter(student=s).exists()]
            for i, s in enumerate(debtors[:16]):
                sp = sponsors[i % 4] if i % 5 else None
                a = BursaryAward.objects.create(student=s, sponsor=sp, term=term, amount=Decimal(rnd.choice([3000, 5000, 8000, 10000])), awarded_by=owner,
                                                reference=f'BUR/{term.academic_year.name}/{i + 1:03d}', awarded_on=today - timedelta(days=rnd.randint(5, 30)))
                if a.internal:
                    bs.apply_internal(a, owner)
            rem = SponsorRemittance.objects.create(sponsor=sponsors[0], amount=Decimal('15000'), reference='CHQ 004512', method='CHEQUE', recorded_by=owner, date=today - timedelta(days=3))
            bs.apply_remittance(rem, owner)
        FeeReminderSettings.for_school(school.pk)
        from parentcomms.models import FeeReminderRun
        if not FeeReminderRun.objects.exists():
                reminders.send_for_current_school(school, None, 'AUTO', (today.replace(day=1) - timedelta(days=1)).strftime('%Y-%m'))
        # ---- staff loans
        profiles = list(PayProfile.objects.filter(active=True)[:3])
        if profiles and not StaffLoan.objects.exists():
            for p, (kind, desc, amt, inst) in zip(profiles, [('ADVANCE', 'School fees advance', 12000, 4000), ('LOAN', 'Emergency loan', 30000, 5000), ('SACCO', 'Mwalimu SACCO', 60000, 6000)]):
                StaffLoan.objects.create(profile=p, kind=kind, description=desc, principal=Decimal(amt), instalment=Decimal(inst), start=today.replace(day=1) - timedelta(days=40), approved_by=owner)
            for p in profiles:
                p.bank_code, p.branch_code, p.id_number = '01', '091', f'2{rnd.randint(1000000, 9999999)}'
                p.save()
        # ---- group
        if not SchoolGroup.objects.exists():
            g = SchoolGroup.objects.create(name='Kericho Diocese Schools', description='Sponsor group dashboard')
            g.schools.set(SchoolProfile.objects.all())
            g.admins.set(User.objects.filter(username__in=['owner', 'admin', 'principal']))
        # ---- timetable cover day
        from timetabling.models import Timetable, Placement, Substitution
        tt = Timetable.objects.filter(status='PUBLISHED').first() or Timetable.objects.first()
        if tt and not Substitution.objects.exists():
            d = today + timedelta(days=(7 - today.weekday()) % 7 or 7)  # next Monday
            day = tt.day_index(d)
            pls = list(Placement.objects.filter(timetable=tt, day=day).select_related('card__teacher', 'period'))
            if pls:
                absent = pls[0].card.teacher
                from timetabling.cover import plan
                for row in plan(tt, d, [absent.pk]):
                    pl = row['pl']
                    Substitution.objects.create(timetable=tt, date=d, absent_teacher=absent, card=pl.card, period=pl.period,
                                                cover=row['suggest'][0]['t'] if row['suggest'] else None, reason='Official duty (KNEC)', work_set='Revise exercise 3, page 42')
