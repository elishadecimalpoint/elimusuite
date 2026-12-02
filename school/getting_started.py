"""Set-up checklist for a new (trial) school: everything it needs to run its real data on ElimuSuite."""
from django.shortcuts import render

from .access_control import permission_required


def _count(model_path, **flt):
    from django.apps import apps
    try:
        return apps.get_model(model_path).objects.filter(**flt).count()
    except Exception:
        return 0


@permission_required('dashboard.view')
def checklist(request):
    school = request.current_school
    steps = [
        ('School details and letterhead', 'school_details', 1 if (school.phone and school.address) else 0, 'Phone, address, logo and head teacher for report cards and receipts.'),
        ('Term dates', 'academic_setup', _count('school.Term'), 'Academic year and the three terms (also used for transport charges).'),
        ('Classes and streams', 'stream_management', _count('school.Stream'), 'e.g. Grade 7 Yellow, Grade 7 Blue.'),
        ('Subjects / learning areas', 'academic_setup', _count('school.Subject'), 'Per class.'),
        ('Learners', 'student_import', _count('school.Student'), 'Register one by one or import from Excel.'),
        ('Parents and guardians', 'guardian_list', _count('school.Guardian'), 'Phone numbers are used for SMS and the parent portal.'),
        ('Teachers and staff', 'register_teacher', _count('school.StaffMember'), 'Teachers you register get the resource library free.'),
        ('Users and roles', 'school_user_access', _count('school.SchoolMembership', school=school), 'Principal, deputy, DOS, bursar…'),
        ('Fee structure', 'fee_structure_list', _count('school.FeeStructure'), 'Fees per class and term.'),
        ('M-Pesa paybill and bank accounts', 'bank_channels', _count('fintech.MpesaConfig') + _count('fintech.BankChannel'), 'So parents can pay and receipts are automatic.'),
        ('Transport routes', 'tr_routes', _count('school.TransportRoute', one_way_charge__isnull=False), 'Only if you run school vehicles.'),
        ('Timetable', 'tt_list', _count('timetabling.Timetable'), 'Generate, adjust by drag and drop, publish.'),
        ('Exams', 'analytics_planner', _count('school.Examination'), 'Plan Opener, Mid-term and End-term for each class.'),
        ('Payroll', 'payroll_staff', _count('payroll.PayProfile'), 'Support staff and BOM teachers.'),
    ]
    from django.urls import reverse, NoReverseMatch
    rows = []
    for title, url, n, hint in steps:
        try:
            link = reverse(url)
        except NoReverseMatch:
            link = ''
        rows.append({'title': title, 'url': link, 'done': n > 0, 'n': n, 'hint': hint})
    done = sum(1 for r in rows if r['done'])
    return render(request, 'school/getting_started.html', {'rows': rows, 'done': done, 'total': len(rows), 'pct': int(done * 100 / len(rows))})
