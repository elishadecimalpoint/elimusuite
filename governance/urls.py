from django.urls import path
from . import views

urlpatterns = [
    path('staff/appraisals/', views.appraisals_home, name='appraisals_home'),
    path('staff/appraisals/cycles/<int:pk>/', views.appraisal_cycle, name='appraisal_cycle'),
    path('staff/appraisals/<int:pk>/', views.appraisal_detail, name='appraisal_detail'),
    path('data-protection/requests/', views.data_requests, name='data_requests'),
    path('data-protection/requests/<int:pk>/', views.data_request_detail, name='data_request_detail'),
    path('data-protection/activity-log/', views.activity_log, name='activity_log'),
]
