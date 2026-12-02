from collections import Counter, defaultdict

from django.urls import reverse

from academics.tests import Base
from school.models import ClassLevel, Stream, Subject, StaffMember, Lesson
from school.tenant import set_current_school_id, reset_current_school_id
from .models import Timetable, TTRoom, LessonCard, TeacherLimit, Placement
from .solver import generate, check_cells
from .views import _apply_preset


class Ctx:
    def __init__(self, pk): self.pk = pk
    def __enter__(self): self.t = set_current_school_id(self.pk)
    def __exit__(self, *a): reset_current_school_id(self.t)


class TTBase(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        with Ctx(cls.school.pk):
            cls.g10 = ClassLevel.objects.create(name='Grade 10', level_type='SENIOR')
            cls.streams = [cls.stream] + [Stream.objects.create(class_level=cls.g10, name=n) for n in ('Yellow', 'Blue')]
            cls.teachers = [StaffMember.objects.create(full_name=f'Teacher {i}', staff_number=f'T{i}', role='Teacher') for i in range(6)]
            subs = [Subject.objects.create(name=n, code=c) for n, c in [('English', 'ENG'), ('Kiswahili', 'KIS'), ('Chemistry', 'CHE'), ('Geography', 'GEO')]]
            cls.lab = TTRoom.objects.create(name='Chemistry Lab')
            cls.tt = Timetable.objects.create(name='T1')
            _apply_preset(cls.tt, 'SECONDARY')
            for si, st in enumerate(cls.streams):
                for i, s in enumerate(subs):
                    c = LessonCard.objects.create(timetable=cls.tt, subject=s, teacher=cls.teachers[(i + si) % 6], per_week=5,
                                                  doubles=1 if s.code == 'CHE' else 0, room=cls.lab if s.code == 'CHE' else None)
                    c.streams.add(st)
            # joint PE lesson for both Grade 10 streams
            pe = Subject.objects.create(name='Physical Education', code='PE')
            cls.joint = LessonCard.objects.create(timetable=cls.tt, subject=pe, teacher=cls.teachers[5], per_week=2)
            cls.joint.streams.set(cls.streams[1:])
            TeacherLimit.objects.create(timetable=cls.tt, teacher=cls.teachers[0], unavailable=['0:1', '0:2', '1:1'], max_per_day=4)

    def ctx(self):
        return Ctx(self.school.pk)


class SolverTests(TTBase):
    def test_generates_complete_clash_free_timetable(self):
        with self.ctx():
            res = generate(self.tt, time_limit=10, seed=1)
            self.assertTrue(res['complete'], res['unplaced'])
            pls = list(Placement.objects.filter(timetable=self.tt).select_related('card', 'period').prefetch_related('card__streams'))
            self.assertEqual(len(pls), sum(c.per_week for c in self.tt.cards.all()))
            teacher_slots, class_slots, room_slots = Counter(), Counter(), Counter()
            for p in pls:
                self.assertEqual(p.period.kind, 'LESSON')
                teacher_slots[(p.card.teacher_id, p.day, p.period_id)] += 1
                for s in p.card.streams.all():
                    class_slots[(s.pk, p.day, p.period_id)] += 1
                if p.card.room_id:
                    room_slots[(p.card.room_id, p.day, p.period_id)] += 1
            for c in (teacher_slots, class_slots, room_slots):
                self.assertEqual(max(c.values()), 1)
            # unavailability and daily limit respected
            t0 = [p for p in pls if p.card.teacher_id == self.teachers[0].pk]
            self.assertFalse({f'{p.day}:{p.period.order}' for p in t0} & {'0:1', '0:2', '1:1'})
            self.assertLessEqual(max(Counter(p.day for p in t0).values()), 4)
            # doubles sit in back-to-back periods on one day
            for card in self.tt.cards.filter(doubles__gt=0):
                units = Counter(p.unit for p in pls if p.card_id == card.pk)
                doubles = [u for u, n in units.items() if n == 2]
                self.assertEqual(len(doubles), card.doubles)
                for u in doubles:
                    a, b = sorted((p for p in pls if p.card_id == card.pk and p.unit == u), key=lambda p: p.period.order)
                    self.assertEqual(a.day, b.day)
                    self.assertEqual(b.period.order, a.period.order + 1)

    def test_locked_lessons_stay_and_clash_check(self):
        with self.ctx():
            generate(self.tt, time_limit=5, seed=2)
            pl = Placement.objects.filter(timetable=self.tt, card__doubles=0).first()
            pl.locked = True
            pl.save()
            spot = (pl.card_id, pl.day, pl.period_id)
            generate(self.tt, time_limit=5, seed=3)
            self.assertTrue(Placement.objects.filter(timetable=self.tt, card_id=spot[0], day=spot[1], period_id=spot[2], locked=True).exists())
            # another lesson of the same class at that slot is a clash
            other = LessonCard.objects.filter(timetable=self.tt, streams__in=pl.card.streams.all()).exclude(pk=pl.card_id).first()
            msgs = check_cells(self.tt, other, [(pl.day, pl.period)], exclude=None)
            self.assertTrue(msgs)


class ViewTests(TTBase):
    def test_principal_full_flow_and_pdfs(self):
        self.staff('dos1', 'dos')
        r = self.client.get(reverse('tt_list'))
        self.assertEqual(r.status_code, 200)
        for tab in ('periods', 'lessons', 'teachers', 'rooms', 'generate'):
            self.assertEqual(self.client.get(reverse('tt_setup', args=[self.tt.pk]) + f'?tab={tab}&teacher={self.teachers[0].pk}').status_code, 200, tab)
        r = self.client.post(reverse('tt_generate', args=[self.tt.pk]), {'seconds': 5})
        self.assertEqual(r.status_code, 302)
        for kind in ('class', 'teacher'):
            self.assertEqual(self.client.get(reverse('tt_view', args=[self.tt.pk]) + f'?kind={kind}').status_code, 200)
        self.assertContains(self.client.get(reverse('tt_summary', args=[self.tt.pk]) + '?mode=teachers'), 'Teacher 0')
        for kind in ('class', 'teacher', 'room', 'summary', 'summary_teachers'):
            r = self.client.get(reverse('tt_pdf', args=[self.tt.pk]) + f'?kind={kind}')
            self.assertEqual(r['Content-Type'], 'application/pdf', kind)
            self.assertTrue(r.content.startswith(b'%PDF'))
        r = self.client.post(reverse('tt_publish', args=[self.tt.pk]))
        with self.ctx():
            self.assertEqual(Timetable.objects.get(pk=self.tt.pk).status, 'PUBLISHED')
            n = sum(c.per_week * c.streams.count() for c in self.tt.cards.all())
            self.assertEqual(Lesson.objects.filter(from_timetable=True).count(), n)

    def test_move_rejects_clash(self):
        with self.ctx():
            generate(self.tt, time_limit=5, seed=4)
            a = Placement.objects.filter(timetable=self.tt, card__doubles=0, card__streams=self.stream).first()
            b = Placement.objects.filter(timetable=self.tt, card__streams=self.stream).exclude(card=a.card).exclude(day=a.day, period=a.period).first()
        self.staff('dp', 'deputy-principal')
        self.client.post(reverse('tt_move', args=[self.tt.pk]), {'placement': a.pk, 'day': b.day, 'period': b.period_id})
        with self.ctx():
            a.refresh_from_db()
            self.assertFalse(a.day == b.day and a.period_id == b.period_id)

    def test_teacher_cannot_manage_but_learner_sees_own(self):
        self.staff('tch', 'teacher')
        self.assertEqual(self.client.get(reverse('tt_setup', args=[self.tt.pk])).status_code, 403)
        with self.ctx():
            generate(self.tt, time_limit=5, seed=5)
            Timetable.objects.filter(pk=self.tt.pk).update(status='PUBLISHED')
        self.client.force_login(self.student_user)
        r = self.client.get(reverse('my_timetable'))
        self.assertContains(r, 'Timetable')
        self.assertContains(r, 'English')


class ConstraintTests(TTBase):
    def test_subject_rules_and_teacher_limits(self):
        from .models import SubjectRule
        with self.ctx():
            eng = Subject.objects.get(code='ENG')
            kis = Subject.objects.get(code='KIS')
            SubjectRule.objects.create(timetable=self.tt, subject_a=eng, subject_b=kis, rule='NOT_CONSECUTIVE', break_separates=False)
            geo = Subject.objects.get(code='GEO')
            che = Subject.objects.get(code='CHE')
            Timetable.objects.filter(pk=self.tt.pk).update(teacher_max_per_day=4, teacher_min_per_day=2)
            self.tt.refresh_from_db()
            res = generate(self.tt, time_limit=10, seed=11)
            self.assertTrue(res['complete'], res['unplaced'])
            lessons = list(self.tt.periods.filter(kind='LESSON'))
            idx = {p.pk: i for i, p in enumerate(lessons)}
            grid = {}
            for pl in Placement.objects.filter(timetable=self.tt).select_related('card').prefetch_related('card__streams'):
                for s in pl.card.streams.all():
                    grid[(s.pk, pl.day, idx[pl.period_id])] = pl.card.subject_id
            for (s, d, i), sub in grid.items():
                nxt = grid.get((s, d, i + 1))
                self.assertFalse({sub, nxt} == {eng.pk, kis.pk}, 'English and Kiswahili follow each other')
            per_day = Counter((pl.card.teacher_id, pl.day) for pl in Placement.objects.filter(timetable=self.tt).select_related('card'))
            self.assertLessEqual(max(per_day.values()), 4)
            self.assertIn('warnings', res)

    def test_not_same_day_rule(self):
        from .models import SubjectRule
        with self.ctx():
            geo, che = Subject.objects.get(code='GEO'), Subject.objects.get(code='CHE')
            # two lessons each a week, so they can sit on different days
            LessonCard.objects.filter(timetable=self.tt, subject__in=[geo, che]).update(per_week=2, doubles=0)
            SubjectRule.objects.create(timetable=self.tt, subject_a=geo, subject_b=che, rule='NOT_SAME_DAY')
            res = generate(self.tt, time_limit=10, seed=3)
            self.assertTrue(res['complete'], res['unplaced'])
            days = defaultdict(set)
            for pl in Placement.objects.filter(timetable=self.tt, card__subject__in=[geo, che]).select_related('card').prefetch_related('card__streams'):
                for s in pl.card.streams.all():
                    days[(s.pk, pl.day)].add(pl.card.subject_id)
            self.assertTrue(all(len(v) == 1 for v in days.values()))


class DragDropTests(TTBase):
    def test_slots_move_swap_unplace_place_and_builder(self):
        self.staff('dos7', 'dos')
        with self.ctx():
            generate(self.tt, time_limit=5, seed=8)
            a = Placement.objects.filter(timetable=self.tt, card__doubles=0, card__streams=self.stream).first()
        r = self.client.get(reverse('tt_slots', args=[self.tt.pk]) + f'?placement={a.pk}')
        cells = r.json()['cells']
        self.assertTrue(any(v == '' for v in cells.values()))
        self.assertTrue(any(v for v in cells.values()))          # some clash reasons
        H = {'HTTP_X_REQUESTED_WITH': 'fetch'}
        # unplace → appears in the tray → place it back on a free cell
        r = self.client.post(reverse('tt_move', args=[self.tt.pk]), {'placement': a.pk, 'action': 'unplace'}, **H)
        self.assertTrue(r.json()['ok'])
        page = self.client.get(reverse('tt_view', args=[self.tt.pk]) + f'?kind=class&id={self.stream.pk}')
        self.assertContains(page, 'tt-chip')
        r = self.client.get(reverse('tt_slots', args=[self.tt.pk]) + f'?card={a.card_id}&length=1')
        free = next(k for k, v in r.json()['cells'].items() if v == '')
        d, p = free.split(':')
        r = self.client.post(reverse('tt_place', args=[self.tt.pk]), {'card': a.card_id, 'length': 1, 'day': d, 'period': p}, **H)
        self.assertTrue(r.json()['ok'], r.json())
        # swap two single lessons of the same class
        with self.ctx():
            x, y = list(Placement.objects.filter(timetable=self.tt, card__doubles=0, card__streams=self.stream).exclude(card=a.card)[:2])
            while y.card_id == x.card_id:
                y = Placement.objects.filter(timetable=self.tt, card__doubles=0, card__streams=self.stream).exclude(card__in=[a.card, x.card]).first()
            xs, ys = (x.day, x.period_id), (y.day, y.period_id)
        r = self.client.post(reverse('tt_move', args=[self.tt.pk]), {'placement': x.pk, 'day': ys[0], 'period': ys[1], 'action': 'move'}, **H)
        with self.ctx():
            x.refresh_from_db(); y.refresh_from_db()
            if r.json()['ok']:
                self.assertEqual((x.day, x.period_id), ys)
        # quick builder: 6 days × 8 lessons
        self.client.post(reverse('tt_setup', args=[self.tt.pk]), {'action': 'build', 'tab': 'periods', 'days_per_week': 6, 'periods_per_day': 8,
                                                                  'lesson_minutes': 35, 'start_time': '08:00', 'break_after_1': 2, 'break_minutes_1': 20,
                                                                  'break_label_1': 'Break', 'break_after_2': 6, 'break_minutes_2': 60, 'break_label_2': 'Lunch'})
        with self.ctx():
            self.tt.refresh_from_db()
            self.assertEqual(self.tt.days, [0, 1, 2, 3, 4, 5])
            self.assertEqual(self.tt.periods.filter(kind='LESSON').count(), 8)
            self.assertEqual(self.tt.periods.filter(kind='LUNCH').count(), 1)
        for tab in ('rules', 'periods', 'teachers'):
            self.assertEqual(self.client.get(reverse('tt_setup', args=[self.tt.pk]) + f'?tab={tab}&teacher={self.teachers[0].pk}').status_code, 200)


class ABWeekAndCoverTests(TTBase):
    def test_two_week_cycle_places_week_a_only_cards_in_week_a(self):
        from datetime import date
        with self.ctx():
            self.tt.weeks = 2
            self.tt.cycle_start = date(2028, 1, 3)
            self.tt.save()
            only_a = LessonCard.objects.filter(timetable=self.tt, subject__code='GEO').first()
            only_a.week_pattern, only_a.per_week = 'A', 3
            only_a.save()
            res = generate(self.tt, time_limit=15, seed=2)
            self.assertTrue(res['complete'], res['unplaced'])
            days = {p.day for p in Placement.objects.filter(card=only_a)}
            self.assertTrue(days and all(d < 7 for d in days))
            self.assertEqual(Placement.objects.filter(card=only_a).count(), 3)
            eng = LessonCard.objects.filter(timetable=self.tt, subject__code='ENG').first()
            self.assertEqual(Placement.objects.filter(card=eng).count(), 10)
            self.assertTrue(any(p.day >= 7 for p in Placement.objects.filter(card=eng)))
            self.assertEqual(self.tt.week_of(date(2028, 1, 10)), 'B')
            self.assertEqual(self.tt.day_index(date(2028, 1, 11)), 8)
            self.assertIn('week A only', ' '.join(check_cells(self.tt, only_a, [(8, self.tt.periods.filter(kind='LESSON').first())])))
        self.staff('dos9', 'dos')
        self.client.post(reverse('tt_publish', args=[self.tt.pk]))
        with self.ctx():
            self.assertTrue(Lesson.objects.filter(week='B').exists())
        self.assertEqual(self.client.get(reverse('tt_view', args=[self.tt.pk])).status_code, 200)

    def test_cover_planner_suggests_free_teacher_and_saves(self):
        from datetime import date
        from .models import Substitution
        with self.ctx():
            generate(self.tt, time_limit=10, seed=1)
            self.tt.status = 'PUBLISHED'
            self.tt.save()
            for t in self.teachers:
                t.phone = '0722000000'
                t.save()
        self.staff('dos8', 'dos')
        d = date(2028, 1, 10)  # Monday
        absent = self.teachers[1]
        r = self.client.get(reverse('tt_cover') + f'?date={d}&absent={absent.pk}')
        self.assertEqual(r.status_code, 200)
        rows = r.context['rows']
        self.assertTrue(rows)
        data = {'date': str(d), 'tt': self.tt.pk, 'absent': [absent.pk], 'notify': '1'}
        for row in rows:
            pl = row['pl']
            self.assertNotIn(absent.pk, [s['t'].pk for s in row['suggest']])
            busy = set(Placement.objects.filter(timetable=self.tt, day=0, period=pl.period).values_list('card__teacher_id', flat=True))
            self.assertTrue(all(s['t'].pk not in busy for s in row['suggest']))
            data[f'cover_{pl.card_id}_{pl.period_id}'] = str(row['suggest'][0]['t'].pk)
        self.client.post(reverse('tt_cover'), data)
        with self.ctx():
            self.assertEqual(Substitution.objects.filter(date=d, cover__isnull=False).count(), len(rows))
            self.assertTrue(Substitution.objects.filter(notified=True).exists())
        r = self.client.get(reverse('tt_cover_slips') + f'?date={d}')
        self.assertEqual(r['Content-Type'], 'application/pdf')


class TimetableMenuTests(TTBase):
    def test_menu_routes_to_master_class_teacher_and_summary(self):
        with self.ctx():
            generate(self.tt, time_limit=5, seed=3)
        self.staff('dos1', 'school-admin')
        page = self.client.get(reverse('tt_browse'))
        self.assertContains(page, 'Master timetable')
        self.assertContains(page, 'Teacher 0')
        b = reverse('tt_browse')
        self.assertRedirects(self.client.get(b, {'go': 1, 'tt': self.tt.pk, 'type': 'master'}), reverse('tt_summary', args=[self.tt.pk]) + '?mode=classes', fetch_redirect_response=False)
        r = self.client.get(b, {'go': 1, 'tt': self.tt.pk, 'type': 'class', 'id': self.streams[1].pk})
        self.assertEqual(r.url, reverse('tt_view', args=[self.tt.pk]) + f'?kind=class&id={self.streams[1].pk}')
        r = self.client.get(b, {'go': 1, 'tt': self.tt.pk, 'type': 'teacher', 'id': self.teachers[2].pk})
        self.assertEqual(self.client.get(r.url).status_code, 200)
        r = self.client.get(b, {'go': 1, 'tt': self.tt.pk, 'type': 'summary'}, follow=True)
        self.assertContains(r, 'Timetable summary')
        self.assertContains(r, 'Teacher 5')
        self.assertContains(r, 'Generator')  # sidebar dropdown items
        self.assertContains(r, 'Planner')

    def test_teacher_sees_only_published(self):
        self.staff('tch1', 'teacher')
        self.assertContains(self.client.get(reverse('tt_browse')), 'not published a timetable yet')
        self.assertEqual(self.client.get(reverse('tt_load', args=[self.tt.pk])).status_code, 302)
        with self.ctx():
            Timetable.objects.filter(pk=self.tt.pk).update(status='PUBLISHED')
        self.assertContains(self.client.get(reverse('tt_browse')), 'Class timetable')
