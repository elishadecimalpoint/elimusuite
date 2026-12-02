from django.urls import path
from . import views

urlpatterns = [
    path('discipline/', views.discipline_list, name='discipline_list'),
    path('discipline/<int:pk>/', views.discipline_case, name='discipline_case'),
    path('sick-bay/', views.health_visits, name='health_visits'),
    path('sick-bay/health-profiles/', views.health_profiles, name='health_profiles'),
    path('clubs/', views.club_list, name='club_list'),
    path('clubs/<int:pk>/', views.club_detail, name='club_detail'),
    path('students/<int:pk>/welfare/', views.learner_welfare, name='learner_welfare'),
]
