from django.urls import path

from . import views

urlpatterns = [
    path('reports/', views.reports_home, name='reports_home'),
    path('reports/<slug:key>/', views.report_view, name='report_view'),
]
