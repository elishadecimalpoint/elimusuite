from django.urls import path
from . import views

urlpatterns = [
    path('groups/', views.group_home, name='group_home'),
    path('groups/<int:pk>/', views.group_dashboard, name='group_dashboard'),
    path('groups/<int:pk>/invoice.pdf', views.group_invoice, name='group_invoice'),
]
