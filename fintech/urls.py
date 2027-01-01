from django.urls import path, re_path

from . import views as v
from . import bank_views as bv
from . import ipsas_views as iv

urlpatterns = [
    path('accounts/statements/', v.ipsas_statements, name='ipsas_statements'),
    path('accounts/annual-report/', iv.annual_report, name='annual_report'),
    path('accounts/reporting-settings/', iv.reporting_settings, name='reporting_settings'),
    path('accounts/assets/', iv.asset_register, name='asset_register'),
    path('accounts/assets/<int:pk>/', iv.asset_detail, name='asset_detail'),
    path('accounts/grants/', iv.grants, name='grant_list'),
    path('accounts/impairment/', iv.impairment, name='impairment'),
    path('accounts/budgets/', v.budget_list, name='budget_list'),
    path('accounts/budgets/<int:pk>/', v.budget_detail, name='budget_detail'),
    path('accounts/periods/', v.period_list, name='period_list'),
    path('finance/mpesa/', v.mpesa_home, name='mpesa_home'),
    path('finance/bank-import/', v.bank_import, name='bank_import'),
    re_path(r'^payments/callback/(?P<token>[\w-]+)/(?P<kind>c2b/confirm|c2b/validate|stk)/$', v.mpesa_callback, name='mpesa_callback'),
    path('portal/fees/', v.portal_fees, name='portal_fees'),
    path('finance/banks/', bv.channels, name='bank_channels'),
    path('finance/banks/txn/<int:pk>/match/', bv.match, name='bank_txn_match'),
    path('payments/callback/bank/<str:token>/', bv.ipn, name='bank_ipn'),
    path('payments/callback/bank/<str:token>/stk/', bv.kcb_stk_callback, name='kcb_stk_callback'),
    path('transport/stops/', v.transport_stops, name='transport_stops'),
    path('library/fines/', v.library_fines, name='library_fines'),
]
