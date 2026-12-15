from django.urls import path
from . import views

urlpatterns = [
    path('finance/overdue/', views.overdue_fees, name='overdue_fees'),
    path('finance/payment-plans/', views.payment_plans, name='payment_plans'),
    path('finance/payment-plans/new/', views.payment_plan_create, name='payment_plan_create'),
    path('finance/payment-plans/<int:pk>/', views.payment_plan_detail, name='payment_plan_detail'),
    path('finance/funds/', views.funds_home, name='funds_home'),
    path('finance/funds/record/', views.fund_transaction_create, name='fund_transaction_create'),
    path('finance/funds/<int:pk>/', views.fund_detail, name='fund_detail'),
    path('finance/leases/', views.leases_home, name='leases_home'),
    path('finance/leases/<int:pk>/', views.lease_detail, name='lease_detail'),
]
