from django.urls import path
from . import views

urlpatterns = [
    path('parents/messages/', views.notice_list, name='parent_notice_list'),
    path('parents/messages/new/', views.compose, name='parent_notice_compose'),
    path('parents/messages/<int:pk>/', views.notice_detail, name='parent_notice_detail'),
    path('parents/fee-reminders/', views.fee_reminders, name='fee_reminders'),
    path('notices/', views.inbox, name='notice_inbox'),
]
