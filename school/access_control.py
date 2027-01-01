"""Role-based permissions for esedu.

Permission checks are enforced in the view layer, not merely by hiding links.
"""
from functools import wraps
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden
from .models import SchoolMembership, SchoolRole

PERMISSIONS = [
    ('dashboard.view', 'View dashboard'),
    ('students.view', 'View students'),
    ('students.register', 'Register students'),
    ('students.edit', 'Edit student records'),
    ('students.delete', 'Delete student records'),
    ('students.import', 'Import students'),
    ('students.promote', 'Promote students'),
    ('guardians.view', 'View guardians'),
    ('guardians.manage', 'Manage guardians'),
    ('staff.view', 'View staff'),
    ('staff.manage', 'Create/edit staff'),
    ('staff.delete', 'Deactivate/delete staff'),
    ('academic.view', 'View academic setup'),
    ('academic.manage', 'Manage academic setup'),
    ('subjects.manage', 'Add and edit subjects'),
    ('exams.view', 'View examinations and results'),
    ('exams.create', 'Create/edit examinations'),
    ('exams.marks', 'Enter examination marks'),
    ('attendance.view', 'View attendance'),
    ('attendance.manage', 'Record attendance'),
    ('timetable.view', 'View timetable'),
    ('timetable.manage', 'Manage timetable'),
    ('library.view', 'View library'),
    ('library.manage', 'Manage library'),
    ('announcements.view', 'View announcements'),
    ('announcements.manage', 'Manage announcements'),
    ('sms.manage', 'Send SMS messages'),
    ('finance.view', 'View finance module'),
    ('finance.manage', 'Manage finance transactions'),
    ('fees.create', 'Create fee structures'),
    ('fees.modify', 'Modify and delete fee structures'),
    ('fees.reverse', 'Reverse a fee structure applied to a class'),
    ('transport.view', 'View transport billing'),
    ('transport.manage', 'Manage routes, assignments and transport bills'),
    ('portal.view', 'View student/guardian portal'),
    ('users.manage', 'Assign user roles'),
    ('school.settings', 'Manage school settings'),
    ('reports.view', 'View school reports'),
    ('reportcards.view', 'View report cards'),
    ('reportcards.edit', 'Edit report cards (ratings and remarks)'),
    ('reportcards.publish', 'Publish report cards to families'),
    ('onlineexams.manage', 'Create and mark online exams'),
    ('curriculum.view', 'View curriculum designs'),
    ('curriculum.manage', 'Manage strands, sub-strands and outcomes'),
    ('lessonplans.manage', 'Write own lesson plans'),
    ('lessonplans.review', 'Review and approve lesson plans'),
    ('classwork.manage', 'Set and mark class work'),
    ('admissions.manage', 'Manage admission applications'),
    ('leave.request', 'Request staff leave'),
    ('leave.approve', 'Approve staff leave'),
    ('messages.use', 'Use internal messages'),
    ('facilities.view', 'View facilities and bookings'),
    ('facilities.manage', 'Manage facilities and bookings'),
    ('calendar.view', 'View school calendar'),
    ('calendar.manage', 'Manage school calendar'),
    ('budgets.manage', 'Manage budgets'),
    ('mpesa.manage', 'Configure M-Pesa and bank integrations'),
    ('ai.use', 'Use AI drafting tools'),
    ('resources.manage', 'Upload school resources to the resource library'),
    ('analytics.view', 'View exam analysis, merit lists, trends and result slips'),
    ('analytics.manage', 'Exam analysis admin: plan exams, choose comparison exams, papers per class, grading and ranking'),
    ('analytics.appoint', 'Appoint exam analysis admins (principal)'),
    ('teachers.register', 'Register teachers (gives them free resource-library access)'),
    ('payroll.view', 'View payroll'),
    ('payroll.manage', 'Prepare payroll and staff pay details'),
    ('payroll.approve', 'Approve payroll (accounting officer)'),
    ('parents.message', 'Send information, results and fee balances to parents'),
    ('classlists.export', 'Print class lists (PDF / Excel)'),
    ('aiquestions.use', 'Generate questions with AI from curriculum designs and notes'),
    ('boarding.view', 'View hostels, boarders and exeats'),
    ('boarding.manage', 'Manage hostels, bed allocations and exeat passes'),
    ('discipline.view', 'View discipline records'),
    ('discipline.manage', 'Record and close discipline cases'),
    ('health.view', 'View health profiles and sick-bay visits (confidential)'),
    ('health.manage', 'Record health profiles and sick-bay visits'),
    ('clubs.view', 'View clubs and societies'),
    ('clubs.manage', 'Manage clubs, members and activities'),
    ('stores.view', 'View stores and stock balances'),
    ('stores.manage', 'Receive and issue stock, adjust balances'),
    ('bursaries.view', 'View bursaries and sponsors'),
    ('bursaries.manage', 'Award bursaries, bill sponsors and record remittances'),
    ('feereminders.manage', 'Configure and send automatic fee reminders'),
    ('groups.view', 'View the combined dashboard of a group of schools'),
    ('gate.view', 'View the gate register (arrivals and departures)'),
    ('gate.manage', 'Operate the gate scan desk and send absence alerts'),
    ('portfolio.view', 'View CBC learner portfolios'),
    ('portfolio.manage', 'Add evidence to CBC learner portfolios'),
    ('backup.manage', 'Make and download school backups (contains personal data)'),
    ('vehicles.view', 'View school vehicles, their running costs and income'),
    ('vehicles.manage', 'Record vehicle fuel, repairs and other costs, and vehicle income'),
    ('badges.view', 'View learner badges and awards'),
    ('badges.manage', 'Create and award learner badges'),
    ('families.view', 'View parent meetings, surveys and consent forms'),
    ('families.manage', 'Run parent meetings, surveys and consent forms'),
    ('appraisals.view', 'View staff appraisals (own, or all for leaders)'),
    ('appraisals.manage', 'Set up appraisal cycles and review staff appraisals'),
    ('learning.view', 'View packaged lessons, learning tools and AI tutor chats'),
    ('learning.manage', 'Create packaged lessons and review AI tutor chats'),
    ('dataprotection.manage', 'Handle data-protection requests (access, correction, deletion)'),
    ('auditlog.view', 'View the school activity log'),
    ('learnerplus.view', 'View the full learner profile: UPI number, documents and comments'),
    ('learnerplus.manage', 'Edit extra learner details, upload documents and post comments'),
    ('leaving.manage', 'Process learners leaving: clearance and leaving certificates'),
    ('optionals.manage', 'Enrol learners in optional subjects'),
    ('staffattendance.manage', 'Take and view the staff attendance register'),
    ('visitors.manage', 'Sign visitors in and out'),
    ('website.manage', 'Edit the school website'),
    ('automations.manage', 'Create and run automations (automatic SMS messages)'),
    ('elearning.view', 'View live classes and learning materials'),
    ('elearning.manage', 'Schedule live classes and post learning materials'),
    ('homework.manage', 'Set homework, mark submissions and give feedback'),
    ('targets.manage', 'Set exam target scores per subject and stream'),
    ('approvals.view', 'Use the approvals inbox'),
]
PERMISSION_MAP = dict(PERMISSIONS)
SENSITIVE_GRANTS = {
    'students.register', 'students.delete', 'staff.manage', 'staff.delete',
    'exams.create', 'exams.edit', 'users.manage', 'school.settings',
    'finance.view', 'finance.manage', 'fees.create', 'fees.modify', 'reportcards.publish', 'budgets.manage', 'mpesa.manage', 'leave.approve', 'leaving.manage', 'automations.manage', 'website.manage',
    'payroll.view', 'payroll.manage', 'payroll.approve', 'parents.message',
    'health.view', 'health.manage', 'bursaries.manage', 'feereminders.manage', 'backup.manage',
}

ROLE_SPECS = {
    'school-admin': ('School Administrator', [
        'reportcards.view','reportcards.edit','reportcards.publish','onlineexams.manage','curriculum.view','curriculum.manage','lessonplans.manage','lessonplans.review','classwork.manage','admissions.manage','leave.request','leave.approve','messages.use','facilities.view','facilities.manage','calendar.view','calendar.manage','ai.use',
        'dashboard.view', 'students.view', 'students.register', 'students.edit',
        'students.delete', 'students.import', 'students.promote', 'guardians.view',
        'guardians.manage', 'staff.view', 'staff.manage', 'staff.delete',
        'academic.view', 'academic.manage', 'exams.view', 'exams.create',
        'exams.marks', 'attendance.view', 'attendance.manage', 'timetable.view',
        'timetable.manage', 'library.view', 'library.manage', 'announcements.view',
        'announcements.manage', 'sms.manage', 'transport.view', 'transport.manage',
        'users.manage', 'school.settings', 'reports.view', 'resources.manage', 'analytics.view', 'analytics.manage', 'analytics.appoint', 'teachers.register',
        'payroll.view', 'payroll.manage', 'payroll.approve', 'parents.message', 'classlists.export', 'aiquestions.use',
    'fees.reverse', 
        'fees.create', 
        'fees.modify', ]),
    'principal': ('Principal', [
        'reportcards.view','reportcards.edit','reportcards.publish','curriculum.view','lessonplans.review','admissions.manage','leave.request','leave.approve','messages.use','facilities.view','calendar.view','calendar.manage',
        'dashboard.view', 'students.view', 'guardians.view', 'staff.view',
        'finance.view', 'exams.view', 'attendance.view', 'timetable.view',
        'library.view', 'announcements.view', 'transport.view', 'reports.view', 'resources.manage', 'analytics.view', 'analytics.manage', 'analytics.appoint', 'teachers.register',
        'payroll.view', 'payroll.approve', 'parents.message', 'classlists.export', 'aiquestions.use',
    'fees.reverse', 
        'fees.create', 
        'fees.modify', ]),
    'bursar': ('Bursar', [
        'leave.request','messages.use','calendar.view','budgets.manage','mpesa.manage',
        'dashboard.view', 'students.view', 'finance.view', 'finance.manage',
        'transport.view', 'transport.manage', 'reports.view',
        'payroll.view', 'payroll.manage', 'parents.message', 'classlists.export',
    'fees.reverse', 
        'fees.create', 
        'fees.modify', ]),
    'examination-officer': ('Examination Officer', [
        'reportcards.view','reportcards.edit','onlineexams.manage','curriculum.view','leave.request','messages.use','calendar.view','ai.use',
        'dashboard.view', 'students.view', 'academic.view', 'exams.view',
        'exams.create', 'exams.marks', 'attendance.view', 'timetable.view', 'reports.view', 'resources.manage', 'analytics.view', 'analytics.manage',
        'teachers.register',
        'parents.message', 'classlists.export', 'aiquestions.use',
    ]),
    'teacher': ('Teacher', [
        'reportcards.view','reportcards.edit','onlineexams.manage','curriculum.view','lessonplans.manage','classwork.manage','leave.request','messages.use','calendar.view','facilities.view','ai.use',
        'dashboard.view', 'students.view', 'academic.view', 'exams.view',
        'exams.marks', 'attendance.view', 'attendance.manage', 'timetable.view',
        'library.view', 'announcements.view',
        'aiquestions.use',
    ]),
    'deputy-principal': ('Deputy Principal', [
        'dashboard.view', 'students.view', 'guardians.view', 'staff.view', 'academic.view', 'exams.view', 'exams.create', 'attendance.view',
        'timetable.view', 'library.view', 'announcements.view', 'announcements.manage', 'reports.view', 'reportcards.view', 'reportcards.edit',
        'curriculum.view', 'lessonplans.review', 'admissions.manage', 'leave.request', 'leave.approve', 'messages.use', 'facilities.view',
        'calendar.view', 'calendar.manage', 'transport.view', 'resources.manage', 'analytics.view', 'analytics.manage', 'teachers.register',
        'timetable.manage',
        'payroll.view', 'parents.message', 'classlists.export', 'aiquestions.use',
    ]),
    'dos': ('Director of Studies (DOS)', [
        'dashboard.view', 'students.view', 'staff.view', 'academic.view', 'academic.manage', 'exams.view', 'exams.create', 'exams.marks',
        'attendance.view', 'timetable.view', 'timetable.manage', 'reports.view', 'reportcards.view', 'reportcards.edit', 'onlineexams.manage',
        'curriculum.view', 'curriculum.manage', 'lessonplans.review', 'leave.request', 'messages.use', 'calendar.view', 'ai.use',
        'resources.manage', 'analytics.view', 'analytics.manage', 'teachers.register',
        'parents.message', 'classlists.export', 'aiquestions.use',
    ]),
    'ict': ('ICT Officer', ['dashboard.view', 'academic.view', 'subjects.manage']),
    'librarian': ('Librarian', [
        'leave.request','messages.use','calendar.view','dashboard.view', 'students.view', 'library.view', 'library.manage']),
    'student': ('Student', ['portal.view']),
    'guardian': ('Parent/Guardian', ['portal.view']),
    'gatekeeper': ('Gate / security officer', ['dashboard.view', 'gate.view', 'gate.manage']),
}
NEW_ROLE_PERMS = {
    'school-admin': ['boarding.view', 'boarding.manage', 'discipline.view', 'discipline.manage', 'health.view', 'health.manage', 'clubs.view',
                     'clubs.manage', 'stores.view', 'stores.manage', 'bursaries.view', 'bursaries.manage', 'feereminders.manage'],
    'principal': ['boarding.view', 'discipline.view', 'discipline.manage', 'health.view', 'clubs.view', 'stores.view', 'bursaries.view',
                  'bursaries.manage', 'feereminders.manage'],
    'bursar': ['boarding.view', 'stores.view', 'stores.manage', 'bursaries.view', 'bursaries.manage', 'feereminders.manage'],
    'deputy-principal': ['boarding.view', 'boarding.manage', 'discipline.view', 'discipline.manage', 'health.view', 'health.manage',
                         'clubs.view', 'clubs.manage', 'stores.view'],
    'dos': ['discipline.view', 'clubs.view', 'clubs.manage'],
    'teacher': ['discipline.view', 'discipline.manage', 'clubs.view'],
    'examination-officer': ['clubs.view'],
}
GATE_PORTFOLIO_PERMS = {
    'school-admin': ['gate.view', 'gate.manage', 'portfolio.view', 'portfolio.manage', 'backup.manage'],
    'principal': ['gate.view', 'portfolio.view', 'backup.manage'],
    'deputy-principal': ['gate.view', 'gate.manage', 'portfolio.view', 'portfolio.manage'],
    'dos': ['portfolio.view', 'portfolio.manage'],
    'teacher': ['gate.view', 'portfolio.view', 'portfolio.manage'],
    'examination-officer': ['portfolio.view'],
}
PLUS_PERMS = {
    'school-admin': ['vehicles.view', 'vehicles.manage', 'badges.view', 'badges.manage', 'families.view', 'families.manage', 'appraisals.view',
                     'appraisals.manage', 'learning.view', 'learning.manage', 'dataprotection.manage', 'auditlog.view'],
    'principal': ['vehicles.view', 'badges.view', 'families.view', 'families.manage', 'appraisals.view', 'appraisals.manage', 'learning.view',
                  'dataprotection.manage', 'auditlog.view'],
    'bursar': ['vehicles.view', 'vehicles.manage'],
    'deputy-principal': ['vehicles.view', 'badges.view', 'badges.manage', 'families.view', 'families.manage', 'appraisals.view', 'appraisals.manage',
                         'learning.view', 'learning.manage'],
    'dos': ['badges.view', 'badges.manage', 'families.view', 'learning.view', 'learning.manage', 'appraisals.view'],
    'teacher': ['badges.view', 'badges.manage', 'families.view', 'learning.view', 'learning.manage', 'appraisals.view'],
    'examination-officer': ['learning.view', 'appraisals.view'],
}
PLUS2_PERMS = {
    'school-admin': ['learnerplus.view', 'learnerplus.manage', 'leaving.manage', 'optionals.manage', 'staffattendance.manage', 'visitors.manage',
                     'website.manage', 'automations.manage', 'elearning.view', 'elearning.manage'],
    'principal': ['learnerplus.view', 'leaving.manage', 'elearning.view'],
    'deputy-principal': ['learnerplus.view', 'learnerplus.manage', 'leaving.manage', 'optionals.manage', 'staffattendance.manage', 'visitors.manage',
                         'elearning.view', 'elearning.manage'],
    'dos': ['learnerplus.view', 'optionals.manage', 'elearning.view', 'elearning.manage'],
    'teacher': ['learnerplus.view', 'elearning.view', 'elearning.manage'],
    'examination-officer': ['learnerplus.view', 'elearning.view'],
    'gatekeeper': ['visitors.manage'],
}
# homework, exam targets and the approvals inbox
for _code, _more in {
    'school-admin': ['homework.manage', 'targets.manage', 'approvals.view'],
    'principal': ['approvals.view', 'targets.manage'],
    'deputy-principal': ['homework.manage', 'targets.manage', 'approvals.view'],
    'dos': ['homework.manage', 'targets.manage'],
    'examination-officer': ['targets.manage'],
    'teacher': ['homework.manage'],
    'bursar': ['approvals.view'],
}.items():
    PLUS2_PERMS.setdefault(_code, []).extend(_more)
for _code, _extra in PLUS2_PERMS.items():
    PLUS_PERMS.setdefault(_code, []).extend(_extra)
for _code, _extra in PLUS_PERMS.items():
    NEW_ROLE_PERMS.setdefault(_code, []).extend(p for p in _extra if p not in NEW_ROLE_PERMS.get(_code, []))
for _code, _extra in GATE_PORTFOLIO_PERMS.items():
    NEW_ROLE_PERMS.setdefault(_code, []).extend(_extra)
for _code, _extra in NEW_ROLE_PERMS.items():
    ROLE_SPECS[_code][1].extend(p for p in _extra if p not in ROLE_SPECS[_code][1])
for _code, _extra in {'school-admin': ['fees.create'], 'principal': ['fees.create'], 'bursar': ['fees.create', 'fees.modify']}.items():
    ROLE_SPECS[_code][1].extend(p for p in _extra if p not in ROLE_SPECS[_code][1])
STAFF_ROLE_CODES = set(ROLE_SPECS) - {'student', 'guardian'}


def ensure_default_roles(school):
    """Create missing standard roles without overwriting an administrator's changes."""
    for code, (name, permissions) in ROLE_SPECS.items():
        SchoolRole.objects.get_or_create(
            school=school, code=code,
            defaults={'name': name, 'permissions': permissions, 'is_system': True},
        )


SUBJECT_ROLE_CODES = {'principal', 'deputy-principal', 'dos', 'examination-officer', 'ict'}


def permissions_for_membership(membership):
    known = set(PERMISSION_MAP)
    permissions = set(membership.extra_permissions or []) & known
    for role in membership.roles.all():
        # Membership roles must always belong to the same school.
        if role.school_id == membership.school_id:
            permissions.update(set(role.permissions or []) & known)
            if role.code in SUBJECT_ROLE_CODES:
                permissions.update({'academic.view', 'subjects.manage'})
    if 'academic.manage' in permissions:
        permissions.add('subjects.manage')
    return permissions


def request_has_permission(request, permission_code):
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    school = getattr(request, 'current_school', None)
    if not school or getattr(school, 'status', 'ACTIVE') != 'ACTIVE':
        return False
    if getattr(request, 'portal_user', False) and permission_code == 'portal.view':
        return True
    return permission_code in getattr(request, 'school_permissions', set())


def permission_required(permission_code):
    """Decorator for function views; unauthorized requests are denied server-side."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not request_has_permission(request, permission_code):
                from django.template.loader import render_to_string
                try:
                    body = render_to_string('school/403.html', {'permission': PERMISSION_MAP.get(permission_code, permission_code)}, request=request)
                except Exception:
                    body = ('You do not have permission to access this esedu function. '
                            'Ask your school administrator to review your assigned role.')
                return HttpResponseForbidden(body)
            return view_func(request, *args, **kwargs)
        return wrapped
    return decorator


def current_membership(user, school):
    if not user or not user.is_authenticated or not school:
        return None
    return SchoolMembership.objects.filter(user=user, school=school, is_active=True).prefetch_related('roles').first()


NEW_PERMISSIONS_BY_ROLE = {code: list(perms) for code, (_name, perms) in ROLE_SPECS.items()}


def sync_system_role_permissions(school=None):
    """Add newly introduced permissions to untouched system roles (never removes any)."""
    qs = SchoolRole.objects.filter(is_system=True)
    if school is not None:
        qs = qs.filter(school=school)
    for role in qs:
        spec = ROLE_SPECS.get(role.code)
        if not spec:
            continue
        merged = sorted(set(role.permissions or []) | set(spec[1]))
        if merged != sorted(role.permissions or []):
            role.permissions = merged
            role.save(update_fields=['permissions', 'updated_at'])
