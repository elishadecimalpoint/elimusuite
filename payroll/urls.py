from django.urls import path
from . import views, extras

urlpatterns = [
    path('payroll/', views.home, name='payroll_home'),
    path('payroll/staff/', views.staff_list, name='payroll_staff'),
    path('payroll/staff/new/', views.profile_edit, name='payroll_profile_new'),
    path('payroll/staff/<int:pk>/', views.profile_edit, name='payroll_profile_edit'),
    path('payroll/settings/', views.settings_view, name='payroll_settings'),
    path('payroll/runs/<int:pk>/', views.run_detail, name='payroll_run'),
    path('payroll/loans/', extras.loans, name='payroll_loans'),
    path('payroll/loans/<int:pk>/', extras.loan_detail, name='payroll_loan'),
    path('payroll/p9/', extras.p9, name='payroll_p9'),
    path('payroll/runs/<int:pk>/<str:kind>/', views.run_export, name='payroll_export'),
    path('payroll/my-payslips/', views.my_payslips, name='my_payslips'),
]
