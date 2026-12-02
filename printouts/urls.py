from django.urls import path
from . import views

urlpatterns = [
    path('print/report-forms/', views.report_forms, name='report_forms'),
    path('print/class-lists/', views.class_lists, name='class_lists'),
]
