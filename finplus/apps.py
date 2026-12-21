from django.apps import AppConfig


class FinplusConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'finplus'
    verbose_name = 'Finance extras: fee payment plans, leases and funds'
