"""Timetable generator.

Hard rules (never broken): a class, a teacher or a room is never in two places at once; teachers are never placed in
slots they are unavailable; teacher and class maximum lessons per day; subject pairs that must not follow each other /
must not share a day; double lessons use two consecutive lesson periods with no
break between them; a subject is spread over the week (no more lessons of a card on one day than needed); locked
lessons stay where they are.

Soft goals (scored): teacher minimum lessons on the days they come in, spread each subject evenly across days, balance each class's day, keep doubles away from the
last periods, and avoid teacher gaps.

Method: lessons are placed hardest first. When no free slot exists, the slot needing the fewest (and least recently
moved) lessons to be displaced is chosen and those lessons are queued again, with a short tabu list so the search does
not cycle. The best state found within the time limit is kept.
"""
import math
import random
import time
from collections import defaultdict, deque

from django.db import transaction
from django.utils import timezone

from .models import Placement, TeacherLimit, SubjectRule


class Unit:
    __slots__ = ('uid', 'card', 'length', 'streams', 'teacher', 'room', 'locked', 'pos', 'unit_no')

    def __init__(self, uid, card, length, streams, teacher, room, locked=False, pos=None, unit_no=0):
        self.uid, self.card, self.length, self.streams, self.teacher, self.room = uid, card, length, streams, teacher, room
        self.locked, self.pos, self.unit_no = locked, pos, unit_no


class Model:
    def __init__(self, timetable):
        self.tt = timetable
        self.days = timetable.cycle_days
        self.two_weeks = timetable.weeks == 2
        periods = list(timetable.periods.order_by('order'))
        self.all_periods = periods
        self.lesson_periods = [p for p in periods if p.kind == 'LESSON']
        self.n = len(self.lesson_periods)
        self.index_of = {p.pk: i for i, p in enumerate(self.lesson_periods)}
        full_pos = {p.pk: k for k, p in enumerate(periods)}
        # a double may start at i if period i+1 follows it directly (no break / lunch between)
        self.pair_start = {i for i in range(self.n - 1)
                           if full_pos[self.lesson_periods[i + 1].pk] == full_pos[self.lesson_periods[i].pk] + 1}
        self.limits = {l.teacher_id: l for l in TeacherLimit.objects.filter(timetable=timetable)}
        self.unavail = {}
        for tid, l in self.limits.items():
            cells = set()
            for key in l.unavailable or []:
                try:
                    d, order = (int(x) for x in str(key).split(':'))
                except ValueError:
                    continue
                for i, p in enumerate(self.lesson_periods):
                    if p.order == order:
                        cells.add((d, i))
                        if self.two_weeks and d < 7:
                            cells.add((d + 7, i))
            self.unavail[tid] = cells
        self.units = []
        self.card_units = defaultdict(list)
        self.cards = {}
        self._build_units()
        self.card_subject = {cid: c.subject_id for cid, c in self.cards.items()}
        self.stream_level = {}
        for c in self.cards.values():
            for st in c.streams.all():
                self.stream_level[st.pk] = st.class_level_id
        # subject rules: subject -> [(other subject, level or None, break separates)]
        self.no_follow = defaultdict(list)
        self.no_same_day = defaultdict(list)
        for r in SubjectRule.objects.filter(timetable=timetable):
            target = self.no_follow if r.rule == 'NOT_CONSECUTIVE' else self.no_same_day
            target[r.subject_a_id].append((r.subject_b_id, r.class_level_id, r.break_separates))
            if r.subject_a_id != r.subject_b_id:
                target[r.subject_b_id].append((r.subject_a_id, r.class_level_id, r.break_separates))

    def max_day(self, teacher):
        lim = self.limits.get(teacher)
        return (lim.max_per_day if lim and lim.max_per_day else None) or self.tt.teacher_max_per_day

    def min_day(self, teacher):
        lim = self.limits.get(teacher)
        return (lim.min_per_day if lim and lim.min_per_day else None) or self.tt.teacher_min_per_day

    def forbidden(self, table, subject, stream):
        level = self.stream_level.get(stream)
        return [(other, brk) for other, lvl, brk in table.get(subject, ()) if lvl is None or lvl == level]

    def _build_units(self):
        uid = 0
        cards = list(self.tt.cards.select_related('subject', 'teacher', 'room').prefetch_related('streams'))
        locked = defaultdict(list)
        for pl in Placement.objects.filter(timetable=self.tt, locked=True).select_related('period'):
            if pl.period_id in self.index_of:
                locked[(pl.card_id, pl.unit)].append((pl.day, self.index_of[pl.period_id]))
        for c in cards:
            self.cards[c.pk] = c
            streams = tuple(sorted(s.pk for s in c.streams.all()))
            mult = 2 if self.two_weeks and c.week_pattern == 'BOTH' else 1
            singles_needed, doubles_needed = (c.per_week - 2 * c.doubles) * mult, c.doubles * mult
            unit_no = 0
            for (cid, un), cells in sorted(locked.items()):
                if cid != c.pk:
                    continue
                cells.sort()
                length = 2 if len(cells) >= 2 else 1
                if length == 2 and doubles_needed > 0:
                    doubles_needed -= 1
                elif length == 1 and singles_needed > 0:
                    singles_needed -= 1
                else:
                    continue
                u = Unit(uid, c.pk, length, streams, c.teacher_id, c.room_id, locked=True, pos=cells[0], unit_no=un)
                self.units.append(u)
                self.card_units[c.pk].append(u)
                uid += 1
                unit_no = max(unit_no, un + 1)
            for _ in range(doubles_needed):
                u = Unit(uid, c.pk, 2, streams, c.teacher_id, c.room_id, unit_no=unit_no)
                self.units.append(u); self.card_units[c.pk].append(u); uid += 1; unit_no += 1
            for _ in range(max(0, singles_needed)):
                u = Unit(uid, c.pk, 1, streams, c.teacher_id, c.room_id, unit_no=unit_no)
                self.units.append(u); self.card_units[c.pk].append(u); uid += 1; unit_no += 1

    def card_days(self, card_id):
        if not self.two_weeks:
            return self.days
        pat = self.cards[card_id].week_pattern
        return [d for d in self.days if pat == 'BOTH' or (pat == 'A') == (d < 7)]

    def per_day_allowed(self, card_id):
        return max(1, math.ceil(len(self.card_units[card_id]) / max(1, len(self.card_days(card_id)))))


class State:
    def __init__(self, model):
        self.m = model
        self.cls = {}
        self.tch = {}
        self.room = {}
        self.card_day = defaultdict(set)
        self.tch_day = defaultdict(int)
        self.cls_day = defaultdict(int)
        self.cls_day_sub = defaultdict(int)   # (stream, day, subject) -> lessons

    def cells(self, u, pos):
        d, i = pos
        return [(d, i + k) for k in range(u.length)]

    def place(self, u, pos):
        u.pos = pos
        for c in self.cells(u, pos):
            for s in u.streams:
                self.cls[(s,) + c] = u
            self.tch[(u.teacher,) + c] = u
            if u.room:
                self.room[(u.room,) + c] = u
        self.card_day[(u.card, pos[0])].add(u.uid)
        self.tch_day[(u.teacher, pos[0])] += u.length
        sub = self.m.card_subject[u.card]
        for s in u.streams:
            self.cls_day[(s, pos[0])] += u.length
            self.cls_day_sub[(s, pos[0], sub)] += 1

    def remove(self, u):
        if u.pos is None:
            return
        for c in self.cells(u, u.pos):
            for s in u.streams:
                self.cls.pop((s,) + c, None)
            self.tch.pop((u.teacher,) + c, None)
            if u.room:
                self.room.pop((u.room,) + c, None)
        self.card_day[(u.card, u.pos[0])].discard(u.uid)
        self.tch_day[(u.teacher, u.pos[0])] -= u.length
        sub = self.m.card_subject[u.card]
        for s in u.streams:
            self.cls_day[(s, u.pos[0])] -= u.length
            self.cls_day_sub[(s, u.pos[0], sub)] -= 1
        u.pos = None

    def hard_ok(self, u, pos):
        m = self.m
        d, i = pos
        if i + u.length > m.n or (u.length == 2 and i not in m.pair_start):
            return False
        if m.two_weeks:
            pat = m.cards[u.card].week_pattern
            if (pat == 'A' and d >= 7) or (pat == 'B' and d < 7):
                return False
        un = m.unavail.get(u.teacher)
        if un and any(c in un for c in self.cells(u, pos)):
            return False
        mx = m.max_day(u.teacher)
        if mx and self.tch_day[(u.teacher, d)] + u.length > mx:
            return False
        if m.tt.class_max_per_day and any(self.cls_day[(s, d)] + u.length > m.tt.class_max_per_day for s in u.streams):
            return False
        same = self.card_day[(u.card, d)] - {u.uid}
        if len(same) >= m.per_day_allowed(u.card):
            return False
        sub = m.card_subject[u.card]
        if m.no_follow.get(sub) or m.no_same_day.get(sub):
            for s in u.streams:
                for other, _ in m.forbidden(m.no_same_day, sub, s):
                    if self.cls_day_sub[(s, d, other)] - (1 if other == sub and u.pos and u.pos[0] == d else 0) > 0:
                        return False
                for other, brk in m.forbidden(m.no_follow, sub, s):
                    for k, adjacent in ((i - 1, (i - 1) in m.pair_start), (i + u.length, (i + u.length - 1) in m.pair_start)):
                        if not 0 <= k < m.n or (brk and not adjacent):
                            continue
                        v = self.cls.get((s, d, k))
                        if v is not None and v is not u and m.card_subject[v.card] == other:
                            return False
        return True

    def conflicts(self, u, pos):
        out = set()
        for c in self.cells(u, pos):
            for s in u.streams:
                v = self.cls.get((s,) + c)
                if v is not None and v is not u:
                    out.add(v)
            v = self.tch.get((u.teacher,) + c)
            if v is not None and v is not u:
                out.add(v)
            if u.room:
                v = self.room.get((u.room,) + c)
                if v is not None and v is not u:
                    out.add(v)
        return out

    def soft(self, u, pos, rnd):
        m = self.m
        d, i = pos
        p = 0.0
        p += 25 * len(self.card_day[(u.card, d)] - {u.uid})
        p += 2 * sum(1 for dd in (d - 1, d + 1) if self.card_day[(u.card, dd)] - {u.uid}) if len(m.card_units[u.card]) <= len(m.days) else 0
        p += 0.6 * sum(self.cls_day[(s, d)] for s in u.streams)
        p += 0.4 * self.tch_day[(u.teacher, d)]
        mn = m.min_day(u.teacher)
        if mn:
            have = self.tch_day[(u.teacher, d)]
            if have == 0:
                p += 4.0          # opening a new day for this teacher
            elif have < mn:
                p -= 3.0          # fill days that are still below the minimum
        if u.length == 2 and i >= m.n - 2:
            p += 1.5
        # avoid creating a gap in the teacher's day
        taught = [k for k in range(m.n) if (u.teacher, d, k) in self.tch]
        if taught and all(abs(k - i) > 1 for k in taught) and not (min(taught) - 1 <= i <= max(taught) + 1):
            p += 1.0
        return p + rnd.random() * 0.8


def generate(timetable, time_limit=25, seed=None, user=None):
    model = Model(timetable)
    rnd = random.Random(seed)
    st = State(model)
    slots = [(d, i) for d in model.days for i in range(model.n)]
    for u in model.units:
        if u.locked and u.pos:
            st.place(u, u.pos)
    free = [u for u in model.units if not u.locked]
    tload = defaultdict(int)
    for u in model.units:
        tload[u.teacher] += u.length

    def difficulty(u):
        return (u.length, bool(u.room), len(u.streams), tload[u.teacher], len(model.unavail.get(u.teacher, ())))

    queue = deque(sorted(free, key=difficulty, reverse=True))
    evictions = defaultdict(int)
    tabu = {}
    impossible = []
    best_unplaced, best = None, None
    started = time.time()
    it, max_it, retries = 0, max(4000, 60 * len(free)), 0
    while (queue or (impossible and retries < 3)) and it < max_it and time.time() - started < time_limit:
        if not queue:  # slots blocked earlier by day limits may have opened up
            queue.extend(impossible)
            impossible, retries = [], retries + 1
        it += 1
        u = queue.popleft()
        options = []
        for pos in slots:
            if not st.hard_ok(u, pos):
                continue
            conf = st.conflicts(u, pos)
            if any(v.locked for v in conf):
                continue
            is_tabu = tabu.get((u.uid, pos), 0) > it
            score = (len(conf) * 100 + sum(evictions[v.uid] for v in conf) * 6 + (500 if is_tabu else 0) + st.soft(u, pos, rnd))
            options.append((score, pos, conf))
        if not options:
            impossible.append(u)
            continue
        score, pos, conf = min(options, key=lambda o: o[0])
        for v in conf:
            tabu[(v.uid, v.pos)] = it + 7 + rnd.randint(0, 5)
            st.remove(v)
            evictions[v.uid] += 1
            queue.appendleft(v)
        st.place(u, pos)
        unplaced_now = sum(1 for x in free if x.pos is None)
        if best_unplaced is None or unplaced_now < best_unplaced:
            best_unplaced = unplaced_now
            best = {x.uid: x.pos for x in model.units}
    if (queue or impossible) and best is not None:  # stopped early: go back to the best state seen
        for x in model.units:
            x.pos = best.get(x.uid)
    placed = [x for x in model.units if x.pos is not None]
    unplaced = [x for x in model.units if x.pos is None]
    with transaction.atomic():
        Placement.objects.filter(timetable=timetable, locked=False).delete()
        rows = []
        for x in placed:
            if x.locked:
                continue
            d, i = x.pos
            for k in range(x.length):
                rows.append(Placement(timetable=timetable, school_id=timetable.school_id, card_id=x.card, day=d,
                                      period=model.lesson_periods[i + k], unit=x.unit_no))
        Placement.objects.bulk_create(rows)
        reasons = []
        for x in unplaced:
            c = model.cards[x.card]
            free_slots = sum(1 for pos in slots if st.hard_ok(x, pos)) if x.pos is None else 0
            reasons.append({'card': c.pk, 'subject': c.subject.name, 'teacher': c.teacher.full_name,
                            'classes': ', '.join(str(s) for s in c.streams.all()), 'length': x.length,
                            'reason': 'No slot satisfies the teacher limits / doubles / spread rules' if x in impossible or not free_slots
                            else 'Clashes could not all be resolved in the time allowed'})
        warnings = []
        tdays = defaultdict(int)
        for x in placed:
            tdays[(x.teacher, x.pos[0])] += x.length
        for (t, d), n_ in sorted(tdays.items()):
            mn = model.min_day(t)
            if mn and n_ < mn:
                c = next(c for c in model.cards.values() if c.teacher_id == t)
                warnings.append(f'{c.teacher.full_name} has only {n_} lesson{"s" if n_ != 1 else ""} on {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d]} (minimum {mn}).')
        total = len(model.units)
        timetable.generated_at = timezone.now()
        timetable.last_result = {
            'units': total, 'placed': len(placed), 'unplaced': reasons, 'iterations': it, 'seconds': round(time.time() - started, 1),
            'periods_needed': sum(x.length for x in model.units), 'complete': not reasons, 'warnings': warnings,
        }
        timetable.save(update_fields=['generated_at', 'last_result', 'updated_at'])
    return timetable.last_result


# ------------------------------------------------------------------ clash checking for manual edits
def occupancy(timetable, exclude_card_unit=None):
    """{('class', stream_id, day, period_id): placement, ('teacher', ...), ('room', ...)}"""
    occ = {}
    for pl in Placement.objects.filter(timetable=timetable).select_related('card').prefetch_related('card__streams'):
        if exclude_card_unit and (pl.card_id, pl.unit) in (exclude_card_unit if isinstance(exclude_card_unit, (list, set)) else [exclude_card_unit]):
            continue
        for s in pl.card.streams.all():
            occ[('class', s.pk, pl.day, pl.period_id)] = pl
        occ[('teacher', pl.card.teacher_id, pl.day, pl.period_id)] = pl
        if pl.card.room_id:
            occ[('room', pl.card.room_id, pl.day, pl.period_id)] = pl
    return occ


def check_cells(timetable, card, cells, exclude=None):
    """Return a list of human-readable clashes for putting `card` in `cells` [(day, period)]."""
    occ = occupancy(timetable, exclude)
    problems = []
    if timetable.weeks == 2 and card.week_pattern in ('A', 'B'):
        if any((d >= 7) == (card.week_pattern == 'A') for d, _ in cells):
            problems.append(f'{card.subject.name} is taught in week {card.week_pattern} only.')
    lim = TeacherLimit.objects.filter(timetable=timetable, teacher=card.teacher).first()
    mx = (lim.max_per_day if lim and lim.max_per_day else None) or timetable.teacher_max_per_day
    if mx:
        for d in {d for d, _ in cells}:
            have = sum(1 for k, v in occ.items() if k[0] == 'teacher' and k[1] == card.teacher_id and k[2] == d)
            if have + sum(1 for dd, _ in cells if dd == d) > mx:
                problems.append(f'{card.teacher.full_name} would have more than {mx} lessons that day.')
    periods = list(timetable.periods.order_by('order'))
    pos = {p.pk: k for k, p in enumerate(periods)}
    lessons = [p for p in periods if p.kind == 'LESSON']
    rules = list(SubjectRule.objects.filter(timetable=timetable).filter(models_q(card.subject_id)).select_related('subject_a', 'subject_b'))
    for r in rules:
        other = r.subject_b if r.subject_a_id == card.subject_id else r.subject_a
        for s in card.streams.all():
            if r.class_level_id and r.class_level_id != s.class_level_id:
                continue
            for d, p in cells:
                if r.rule == 'NOT_SAME_DAY':
                    if any(k[0] == 'class' and k[1] == s.pk and k[2] == d and v.card.subject_id == other.pk for k, v in occ.items()):
                        problems.append(f'{card.subject.name} and {other.name} must not be on the same day for {s}.')
                    continue
                li = next((i for i, x in enumerate(lessons) if x.pk == p.pk), None)
                for j in (li - 1, li + 1) if li is not None else ():
                    if not 0 <= j < len(lessons) or (j == li - 1 and (d, lessons[j].pk) in cells) or (j == li + 1 and (d, lessons[j].pk) in cells):
                        continue
                    if r.break_separates and abs(pos[lessons[j].pk] - pos[p.pk]) != 1:
                        continue
                    v = occ.get(('class', s.pk, d, lessons[j].pk))
                    if v and v.card.subject_id == other.pk:
                        problems.append(f'{card.subject.name} must not follow {other.name} for {s}.')
    for d, p in cells:
        if lim and f'{d}:{p.order}' in (lim.unavailable or []):
            problems.append(f'{card.teacher.full_name} is not available {p.label}.')
        for s in card.streams.all():
            other = occ.get(('class', s.pk, d, p.pk))
            if other:
                problems.append(f'{s} already has {other.card.subject.name} then.')
        other = occ.get(('teacher', card.teacher_id, d, p.pk))
        if other:
            problems.append(f'{card.teacher.full_name} already teaches {other.card.subject.name} then.')
        if card.room_id:
            other = occ.get(('room', card.room_id, d, p.pk))
            if other:
                problems.append(f'{card.room} is in use then.')
    return list(dict.fromkeys(problems))


def models_q(subject_id):
    from django.db.models import Q
    return Q(subject_a_id=subject_id) | Q(subject_b_id=subject_id)
