"""CBC / CBE school structure: categories, grades and level types."""

CATEGORIES = [
    ('PRIMARY', 'Primary school (PP1 – Grade 6)', ['PP1', 'PP2'] + [f'Grade {i}' for i in range(1, 7)]),
    ('JUNIOR', 'Junior school (Grade 7 – Grade 9)', [f'Grade {i}' for i in range(7, 10)]),
    ('SENIOR', 'Senior school (Grade 10 – Grade 12)', [f'Grade {i}' for i in range(10, 13)]),
]
CATEGORY_CHOICES = [(c, label) for c, label, _ in CATEGORIES]
ALL_GRADES = [g for _, _, grades in CATEGORIES for g in grades]
GRADE_ORDER = {g: i for i, g in enumerate(ALL_GRADES)}


def level_type_for(name):
    name = (name or '').strip()
    if name in ('PP1', 'PP2', 'PP3'):
        return 'PP'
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
        return ['PRIMARY', 'JUNIOR']
    cats = [c for c, flag in (('PRIMARY', profile.offers_primary), ('JUNIOR', profile.offers_junior), ('SENIOR', profile.offers_senior)) if flag]
    return cats or ['PRIMARY', 'JUNIOR']


def allowed_grades(profile):
    """Grades the school may register, in order (PP1 … Grade 12), for the categories it offers."""
    cats = set(categories_for(profile))
    return [g for c, _, grades in CATEGORIES if c in cats for g in grades]


def sort_key(name):
    return GRADE_ORDER.get(name, 99), name
