from django.urls import path
from . import views

urlpatterns = [
    path('boarding/', views.home, name='boarding_home'),
    path('boarding/hostels/<int:pk>/', views.hostel, name='boarding_hostel'),
    path('boarding/boarders/', views.allocations, name='boarding_allocations'),
    path('boarding/exeats/', views.exeats, name='boarding_exeats'),
    path('boarding/exeats/<int:pk>/gate-pass.pdf', views.gate_pass, name='boarding_gate_pass'),
]
