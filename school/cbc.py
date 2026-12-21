"""School structure: categories, grades and level types.

Early childhood (Baby Class, Playgroup 1–2, PP1–PP2), CBC primary / junior / senior (Grade 1–12) and tertiary
(TVET, college, TVC or other: Year 1–4, each year split into two or three semesters).
"""

EARLY_GRADES = ['Baby Class', 'Playgroup 1', 'Playgroup 2', 'PP1', 'PP2']
TERTIARY_GRADES = [f'Year {i}' for i in range(1, 5)]

CATEGORIES = [
    ('EARLY', 'Pre-primary (Baby Class – PP2)', EARLY_GRADES),
    ('PRIMARY', 'Primary school (Grade 1 – Grade 6)', [f'Grade {i}' for i in range(1, 7)]),
    ('JUNIOR', 'Junior school (Grade 7 – Grade 9)', [f'Grade {i}' for i in range(7, 10)]),
    ('SENIOR', 'Senior school (Grade 10 – Grade 12)', [f'Grade {i}' for i in range(10, 13)]),
    ('TERTIARY', 'Tertiary: TVET / college / TVC (Year 1 – Year 4)', TERTIARY_GRADES),
]
CATEGORY_CHOICES = [(c, label) for c, label, _ in CATEGORIES]
ALL_GRADES = [g for _, _, grades in CATEGORIES for g in grades]
GRADE_ORDER = {g: i for i, g in enumerate(ALL_GRADES)}

TERTIARY_TYPES = [('TVET', 'TVET institution'), ('COLLEGE', 'College'), ('TVC', 'Technical and Vocational College (TVC)'), ('OTHER', 'Other')]
SEMESTER_CHOICES = [(2, 'Two semesters a year'), (3, 'Three semesters a year')]
DEFAULT_CATEGORIES = ['EARLY', 'PRIMARY', 'JUNIOR']
PP_NAMES = set(EARLY_GRADES) | {'PP3'}


def level_type_for(name):
    name = (name or '').strip()
    if name in PP_NAMES:
        return 'PP'
    if name in TERTIARY_GRADES:
        return 'TERTIARY'
    if name.startswith('Grade '):
        try:
            n = int(name.split(' ', 1)[1])
        except (ValueError, IndexError):
            return 'OTHER'
        if 1 <= n <= 6:
            return 'PRIMARY'
        if 7 <= n <= 9:
            return 'JUNIOR'
        if 10 <= n <= 12:
            return 'SENIOR'
    return 'OTHER'


def categories_for(profile):
    if profile is None:
        return list(DEFAULT_CATEGORIES)
    flags = (('EARLY', profile.offers_early), ('PRIMARY', profile.offers_primary), ('JUNIOR', profile.offers_junior),
             ('SENIOR', profile.offers_senior), ('TERTIARY', profile.offers_tertiary))
    return [c for c, flag in flags if flag] or list(DEFAULT_CATEGORIES)


def allowed_grades(profile):
    """Classes the school may register, in order (Baby Class … Grade 12 … Year 4), for the categories it offers."""
    cats = set(categories_for(profile))
    return [g for c, _, grades in CATEGORIES if c in cats for g in grades]


def semesters_per_year(profile):
    n = getattr(profile, 'tertiary_semesters', 2)
    return n if n in (2, 3) else 2


def sort_key(name):
    return GRADE_ORDER.get(name, 99), name


# --- Senior-most class and automatic promotion -------------------------------------------------------------
FINAL_GRADE_CHOICES = [('Grade 6', 'Grade 6 (end of primary school)'), ('Grade 9', 'Grade 9 (end of junior school)'), ('Grade 12', 'Grade 12 (end of senior school)')]
_FINAL_NEEDS = {'Grade 6': 'PRIMARY', 'Grade 9': 'JUNIOR', 'Grade 12': 'SENIOR'}


def final_grade_options(profile):
    """The senior-most classes this school may choose from: only those whose level it offers."""
    cats = set(categories_for(profile))
    return [(g, label) for g, label in FINAL_GRADE_CHOICES if _FINAL_NEEDS[g] in cats]


def final_grade_for(profile):
    """The school's senior-most class: the one it chose, else the highest of Grade 6 / 9 / 12 it offers (None if it offers none)."""
    valid = [g for g, _ in final_grade_options(profile)]
    chosen = getattr(profile, 'final_grade', '') or ''
    if chosen in valid:
        return chosen
    return valid[-1] if valid else None
