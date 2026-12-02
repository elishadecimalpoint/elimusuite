from django.apps import AppConfig


class FintechConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'fintech'
    verbose_name = 'Finance: IPSAS, budgets, M-Pesa and bank'

    def ready(self):
        from . import signals  # noqa: F401
