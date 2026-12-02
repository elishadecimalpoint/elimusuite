from django.urls import path
from . import views

urlpatterns = [
    path('bursaries/', views.home, name='bursary_home'),
    path('bursaries/sponsors/', views.sponsor_list, name='sponsor_list'),
    path('bursaries/sponsors/<int:pk>/', views.sponsor_detail, name='sponsor_detail'),
]
