"""Staff navigation: ten collapsible sections (Teaching … Platform), defined once.

The sidebar and the dashboard's "Sections" tiles are both drawn from this list, so they always agree. Permission rules are the
same flags the old hand-written sidebar used (`can_<permission>`); an item with no flags is always shown.
"""
from dataclasses import dataclass, field
from django.urls import NoReverseMatch, reverse


@dataclass
class Item:
    url: str                    # URL name (or a literal path starting with "/")
    label: str
    icon: str
    any_of: tuple = ()          # shown when ANY of these flags is true (flag = permission with "." → "_", without "can_")
    hide_if: str = ''           # hidden when this flag is true
    match: str = ''             # url names (comma separated, * wildcard) that mark the item as the current page
    special: str = ''           # '', 'group_admin' or 'superuser'


def I(url, label, icon, *any_of, hide_if='', match='', special=''):
    return Item(url, label, icon, tuple(any_of), hide_if, match, special)


@dataclass
class Section:
    key: str
    title: str
    icon: str
    tone: str                   # css colour class suffix (es-tone-<tone>)
    blurb: str
    entries: list = field(default_factory=list)   # Item or str (sub-heading)


SECTIONS = [
    Section('teaching', 'Teaching', 'school', 'green', 'Timetables, attendance, exams and results', [
        'Every day',
        I('tt_browse', 'Timetables', 'grid', 'timetable_view', match='tt_browse,tt_view,tt_summary,tt_load,timetable'),
        I('tt_list', 'Generator', 'grid', 'timetable_manage', match='tt_list,tt_setup,tt_generate'),
        I('tt_cover', 'Planner', 'users', 'timetable_manage', match='tt_cover*'),
        I('my_timetable', 'My timetable', 'calendar-grid', 'timetable_view', hide_if='timetable_manage', match='my_timetable'),
        I('attendance_register', 'Attendance', 'clipboard', 'attendance_manage', match='attendance*'),
        I('attendance_report', 'Attendance', 'clipboard', 'attendance_view', hide_if='attendance_manage', match='attendance*'),
        I('lesson_attendance_home', 'Lesson attendance', 'clipboard-check', 'attendance_view', match='lesson_*'),
        'Planning',
        I('curriculum_home', 'Curriculum', 'book', 'curriculum_view', match='curriculum*'),
        I('coverage_home', 'Syllabus coverage', 'list-tree', 'curriculum_view', match='coverage_*'),
        I('lessonplan_list', 'Lesson plans', 'notebook', 'lessonplans_manage', 'lessonplans_review', match='lessonplan*'),
        I('teaching_assignments', 'Teaching assignments', 'users', 'exams_view', match='teaching_assignments'),
        'Learner work',
        I('classwork_list', 'Class work', 'book-open', 'classwork_manage', match='classwork*'),
        I('exam_list', 'Online exams', 'laptop', 'onlineexams_manage', match='exam_*,question_*,attempt_*'),
        I('aiq_home', 'AI question generator', 'sparkles', 'aiquestions_use', match='aiq_*'),
        I('packaged_lessons', 'Packaged lessons', 'book-open', 'learning_view', match='packaged_lesson*'),
        I('learning_tools', 'Learning tools & AI tutor', 'sparkles', 'learning_view', match='learning_tool*,tutor_chat*'),
        I('portfolio_home', 'CBC portfolios', 'notebook', 'portfolio_view', match='portfolio_*'),
        I('live_classes', 'Live classes', 'laptop', 'elearning_view', match='live_*'),
        I('materials', 'Learning materials', 'book-open', 'elearning_view', match='material*'),
        I('homework_list', 'Homework', 'notebook', 'homework_manage', match='homework_*'),
        I('optional_subjects', 'Optional subjects', 'list-tree', 'optionals_manage', match='optional_subjects'),
        'Results',
        I('assessment_home', 'Assessments', 'clipboard-check', 'exams_view', match='assessment_home,examination_marks,examination_results,marks_entry'),
        I('examination_list', 'Manage exams', 'settings', 'exams_create', match='examination_list,examination_create,examination_edit,subject_paper*,analytics_planner'),
        I('analytics_home', 'Exam analytics', 'chart', 'analytics_view', match='analytics_*'),
        I('analytics_heatmap', 'Subject heatmap', 'chart', 'analytics_view', match='analytics_heatmap'),
        I('targets_compare', 'Targets vs results', 'chart', 'analytics_view', match='targets_compare'),
        I('targets_home', 'Exam targets', 'chart', 'targets_manage', match='targets_home'),
        I('report_card_list', 'Report cards', 'report', 'reportcards_view', match='report_card*'),
        I('report_forms', 'Print report forms', 'printer', 'reportcards_view', match='report_forms'),
        I('class_lists', 'Class lists', 'table', 'classlists_export', match='class_lists'),
        I('comment_bank', 'Comment bank', 'pen', 'reportcards_view', match='comment_bank*'),
        I('badges_home', 'Badges', 'heart', 'badges_view', match='badge*'),
    ]),
    Section('people', 'People', 'learners', 'blue', 'Learners, families and staff', [
        'Learners',
        I('approvals_inbox', 'Approvals inbox', 'clipboard-check', 'approvals_view', match='approvals_inbox'),
        I('student_list', 'Learners', 'learners', 'students_view', match='student_*,admission_register'),
        I('alumni_list', 'Alumni', 'users', 'students_view', match='alumni_list'),
        I('id_cards_page', 'ID cards', 'user-check', 'gate_view', match='id_card*'),
        I('leaving_list', 'Leaving & clearance', 'plane', 'leaving_manage', match='leaving_*'),
        I('my_mentions', 'Comments for me', 'send', 'learnerplus_view', match='my_mentions'),
        I('gate_desk', 'Gate attendance', 'user-check', 'gate_manage', match='gate_*'),
        I('gate_today', 'Gate attendance', 'user-check', 'gate_view', hide_if='gate_manage', match='gate_*'),
        I('visitors_home', 'Visitors', 'user-check', 'visitors_manage', match='visitor*'),
        I('admission_list', 'Admissions', 'user-plus', 'admissions_manage', match='admission_list,admission_detail,admission_create,admission_action'),
        I('stream_management', 'Classes', 'users', 'academic_manage', match='stream_management'),
        'Families',
        I('guardian_list', 'Parents & guardians', 'heart', 'guardians_view', match='guardian*'),
        I('message_inbox', 'Communication', 'send', 'messages_use', match='message*,announcement*,sms*'),
        I('parent_notice_list', 'Message parents', 'users', 'parents_message', match='parent_notice*'),
        I('notice_inbox', 'Notices', 'info', 'messages_use', match='notice_inbox'),
        I('meetings_home', 'Parent meetings', 'calendar', 'families_view', match='meeting*'),
        I('surveys_home', 'Surveys', 'clipboard-check', 'families_view', match='survey_detail,surveys_home'),
        I('consents_home', 'Consent forms', 'pen', 'families_view', match='consent*'),
        'Staff',
        I('staff_list', 'Staff', 'staff', 'staff_view', match='staff*'),
        I('register_teacher', 'Register teachers', 'user-plus', 'teachers_register', match='register_teacher'),
        I('leave_list', 'Leave', 'plane', 'leave_request', match='leave*'),
        I('staff_attendance', 'Staff attendance', 'clipboard-check', 'staffattendance_manage', match='staff_attendance*'),
        I('appraisals_home', 'Appraisals', 'clipboard-check', 'appraisals_view', match='appraisal*'),
        I('my_payslips', 'My payslips', 'banknote', 'leave_request', hide_if='payroll_view', match='my_payslips'),
        I('my_surveys', 'My surveys', 'clipboard-check', 'messages_use', match='my_surveys,survey_answer'),
    ]),
    Section('welfare', 'Welfare & boarding', 'heart', 'rose', 'Boarding, health, discipline and clubs', [
        I('boarding_home', 'Boarding & hostels', 'building', 'boarding_view', match='boarding_*'),
        I('discipline_list', 'Discipline', 'shield', 'discipline_view', match='discipline_*'),
        I('health_visits', 'Health & sick bay', 'heart', 'health_view', match='health_*'),
        I('club_list', 'Clubs & societies', 'users', 'clubs_view', match='club_*'),
    ]),
    Section('fees', 'Fees', 'coins', 'amber', 'Balances, payments and M-Pesa', [
        I('arrears_report', 'Balances', 'coins', 'finance_view', match='arrears_report,student_statement,fee_charge_list'),
        I('payment_list', 'Payments', 'banknote', 'finance_view', match='payment*'),
        I('overdue_fees', 'Overdue fees & plans', 'calendar-days', 'finance_view', match='overdue_fees,payment_plan*'),
        I('fee_structure_list', 'Fee structure', 'table', 'finance_view', 'fees_create', match='fee_structure*'),
        I('mpesa_home', 'M-Pesa', 'phone', 'finance_view', match='mpesa*'),
        I('bank_channels', 'Paybill & banks', 'landmark', 'mpesa_manage', match='bank_channels'),
        I('bursary_home', 'Bursaries & sponsors', 'heart', 'bursaries_view', match='bursary_*,sponsor_*'),
        I('fee_reminders', 'Fee reminders (auto)', 'send', 'feereminders_manage', match='fee_reminders'),
    ]),
    Section('transport', 'Transport', 'bus', 'cyan', 'Routes, learners on transport and vehicles', [
        I('tr_routes', 'Routes & charges', 'bus', 'transport_view', match='tr_routes'),
        I('tr_learners', 'Learners on transport', 'users', 'transport_view', match='tr_learners'),
        I('transport_setup', 'Vehicles & invoices', 'truck', 'transport_view', match='transport*'),
    ]),
    Section('payroll', 'Payroll', 'banknote', 'violet', 'Salaries, staff loans and P9 forms', [
        I('payroll_home', 'Payroll', 'banknote', 'payroll_view', match='payroll_home,payroll_run,payroll_settings'),
        I('payroll_staff', 'Staff pay details', 'staff', 'payroll_view', match='payroll_staff,payroll_profile*'),
        I('payroll_loans', 'Staff loans', 'coins', 'payroll_view', match='payroll_loan*'),
        I('payroll_p9', 'P9 forms', 'report', 'payroll_view', match='payroll_p9'),
    ]),
    Section('accounts', 'Accounts', 'landmark', 'indigo', 'Ledger, statements, budgets and spending', [
        I('finance_dashboard', 'Finance overview', 'chart', 'finance_view', match='finance_dashboard,finance_reconciliation'),
        I('cashflow_forecast', 'Cash-flow forecast', 'chart', 'finance_view', match='cashflow_forecast'),
        I('cashbook', 'Cashbook & bank', 'landmark', 'finance_view', match='cashbook*,expense*,petty_cash*,bank_*,statement_line*,bank_import*'),
        I('fleet_home', 'Vehicles (fuel & repairs)', 'truck', 'vehicles_view', match='fleet_*'),
        I('ipsas_statements', 'Statements', 'scale', 'finance_view', match='ipsas*,financial_statements,trial_balance'),
        I('annual_report', 'Annual report (IPSAS)', 'report', 'finance_view', match='annual_report,reporting_settings,impairment'),
        I('impairment', 'Doubtful fees', 'alert', 'finance_view', match='impairment'),
        I('journal_list', 'Journals', 'pen', 'finance_view', match='journal*,ledger*'),
        I('budget_list', 'Chart and budgets', 'list-tree', 'finance_view', match='budget*'),
        I('supplier_list', 'Suppliers & procurement', 'truck', 'finance_view', match='supplier*,purchase_order*,voucher*'),
        I('asset_register', 'Fixed assets', 'landmark', 'finance_view', match='asset_*'),
        I('grant_list', 'Grants & capitation', 'coins', 'finance_view', match='grant_*'),
        I('funds_home', 'Funds', 'coins', 'finance_view', match='fund*'),
        I('leases_home', 'Leases', 'building', 'finance_view', match='lease*'),
    ]),
    Section('stores', 'Stores', 'table', 'orange', 'Stock, issues and inventory', [
        I('stores_home', 'Stores & inventory', 'table', 'stores_view', match='stores_*'),
    ]),
    Section('school', 'School', 'school', 'teal', 'Reports, library, calendar and settings', [
        'Campus',
        I('reports_home', 'Reports', 'chart', match='reports_home,report_view'),
        I('resource_home', 'esedu Repository', 'book-open', match='resource_*'),
        I('library_home', 'Library', 'library', 'library_view', match='library*,book_*,loan_*,reservation_*'),
        I('facility_list', 'Facilities', 'building', 'facilities_view', match='facility*,booking*'),
        I('calendar_home', 'Calendar', 'calendar', 'calendar_view', match='calendar*,event_*'),
        I('academic_setup', 'Term dates & setup', 'calendar-days', 'academic_view', match='academic*'),
        'Settings',
        I('school_details', 'School details', 'school', 'school_settings', match='school_details'),
        I('school_user_access', 'Users & roles', 'shield', 'users_manage', match='school_user*'),
        I('security_settings', 'Sign-in security', 'shield', 'school_settings', match='security_settings'),
        I('backup_list', 'Backups', 'download', 'backup_manage', match='backup_*'),
        I('ai_drafting', 'AI drafting', 'sparkles', 'ai_use', match='ai_drafting'),
        I('site_settings', 'School website', 'globe', 'website_manage', match='site_*'),
        I('automations_home', 'Automations', 'sparkles', 'automations_manage', match='automation*'),
        I('group_home', 'Group dashboard', 'globe', special='group_admin', match='group_*'),
        'Data protection',
        I('data_requests', 'Data requests', 'shield', 'dataprotection_manage', match='data_request*'),
        I('activity_log', 'Activity log', 'report', 'auditlog_view', match='activity_log'),
        'Help',
        I('help_support', 'Help & support', 'phone', match='help_support'),
    ]),
    Section('platform', 'Platform', 'globe', 'slate', 'Schools, members and administration', [
        I('platform_school_list', 'Platform schools', 'globe', special='superuser', match='platform_school*'),
        I('resource_manage', 'Library & members', 'library', special='superuser', match='resource_manage*,resource_members'),
        I('/admin/', 'Administration', 'settings', special='superuser'),
    ]),
]


def _is_current(current, match):
    return any(current == p or (p.endswith('*') and current.startswith(p[:-1])) for p in match.split(',') if p)


def _visible(item, flags, user):
    if item.special == 'superuser' and not user.is_superuser:
        return False
    if item.special == 'group_admin' and not (user.is_superuser or user.school_groups_admin.exists()):
        return False
    if item.any_of and not any(flags.get('can_' + f) for f in item.any_of):
        return False
    if item.hide_if and flags.get('can_' + item.hide_if):
        return False
    return True


def build_sections(user, flags, current_url_name):
    """Sections the user can see, each with its visible entries (sub-headings only when something follows them)."""
    out = []
    for sec in SECTIONS:
        entries, pending, count, active = [], None, 0, False
        for e in sec.entries:
            if isinstance(e, str):
                pending = e
                continue
            if not _visible(e, flags, user):
                continue
            if e.url.startswith('/'):
                url, is_active = e.url, False
            else:
                try:
                    url = reverse(e.url)
                except NoReverseMatch:
                    continue
                is_active = _is_current(current_url_name, e.match or e.url)
            if pending:
                entries.append({'heading': pending})
                pending = None
            entries.append({'url': url, 'label': e.label, 'icon': e.icon, 'active': is_active})
            count += 1
            active = active or is_active
        if count:
            out.append({'key': sec.key, 'title': sec.title, 'icon': sec.icon, 'tone': sec.tone, 'blurb': sec.blurb, 'entries': entries, 'count': count, 'open': active})
    return out
