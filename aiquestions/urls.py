from django.urls import path
from . import views

urlpatterns = [
    path('ai-questions/', views.home, name='aiq_home'),
    path('ai-questions/upload/', views.upload, name='aiq_upload'),
    path('ai-questions/<int:pk>/', views.set_detail, name='aiq_set'),
    path('ai-questions/<int:pk>/pdf/', views.set_pdf, name='aiq_pdf'),
]
