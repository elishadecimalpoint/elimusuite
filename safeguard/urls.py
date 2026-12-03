from django.urls import path
from . import views, login_views, stepup

urlpatterns = [
    path('accounts/login/verify/', login_views.verify, name='login_verify'),
    path('security/', views.security_settings, name='security_settings'),
    path('security/confirm/', stepup.verify, name='stepup_verify'),
    path('security/backups/', views.backup_list, name='backup_list'),
    path('security/backups/<int:pk>/download/', views.backup_download, name='backup_download'),
    path('jobs/run/', views.run_jobs, name='run_jobs'),
]
