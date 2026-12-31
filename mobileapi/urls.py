from django.urls import path
from . import views_core as c, views_teach as t, views_family as f, views_desks as d, views_admin as a

urlpatterns = [
    path('api/v1/auth/login', c.login, name='api_login'),
    path('api/v1/auth/verify', c.verify, name='api_verify'),
    path('api/v1/auth/logout', c.logout, name='api_logout'),
    path('api/v1/auth/reverify', c.reverify, name='api_reverify'),
    path('api/v1/auth/reverify/confirm', c.reverify_confirm, name='api_reverify_confirm'),
    path('api/v1/auth/web-session', c.web_session, name='api_web_session'),
    path('api/v1/me', c.me, name='api_me'),
    path('api/v1/me/school', c.select_school, name='api_select_school'),
    path('api/v1/notices', c.notices, name='api_notices'),
    path('api/v1/menu', c.menu, name='api_menu'),
    # teachers
    path('api/v1/timetable/me', t.my_timetable, name='api_my_timetable'),
    path('api/v1/classes', t.classes, name='api_classes'),
    path('api/v1/attendance', t.attendance_sheet, name='api_attendance'),
    path('api/v1/attendance/save', t.attendance_save, name='api_attendance_save'),
    path('api/v1/exams', t.exams, name='api_exams'),
    path('api/v1/exams/<int:pk>/marks', t.marks_sheet, name='api_marks'),
    path('api/v1/exams/<int:pk>/marks/save', t.marks_save, name='api_marks_save'),
    # parents and learners
    path('api/v1/children', f.children, name='api_children'),
    path('api/v1/children/<int:pk>', f.child_detail, name='api_child'),
    path('api/v1/children/<int:pk>/statement', f.child_statement, name='api_child_statement'),
    path('api/v1/children/<int:pk>/timetable', f.child_timetable, name='api_child_timetable'),
    path('api/v1/children/<int:pk>/report-cards/<int:card>/pdf', f.child_report_pdf, name='api_child_report_pdf'),
    path('api/v1/children/<int:pk>/pay', f.child_pay, name='api_child_pay'),
    # desks
    path('api/v1/gate/scan', d.gate_scan, name='api_gate_scan'),
    path('api/v1/gate/today', d.gate_today, name='api_gate_today'),
    path('api/v1/library/scan', d.library_scan, name='api_library_scan'),
    # administration and fees
    path('api/v1/dashboard', a.dashboard, name='api_dashboard'),
    path('api/v1/students', a.students, name='api_students'),
    path('api/v1/students/<int:pk>', a.student_detail, name='api_student'),
    path('api/v1/balances', a.balances, name='api_balances'),
    path('api/v1/payments', a.payments, name='api_payments'),
    path('api/v1/payments/new', a.payment_create, name='api_payment_create'),
    path('api/v1/payments/<int:pk>', a.payment_detail, name='api_payment'),
    path('api/v1/terms', a.terms, name='api_terms'),
]
