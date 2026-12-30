from django.apps import AppConfig
class SchoolConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'school'

    def ready(self):
        from . import signals  # noqa: F401
        from . import tenant_forms
        tenant_forms.install()
