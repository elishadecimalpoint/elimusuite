from django.contrib import admin
from .models import SchoolGroup


@admin.register(SchoolGroup)
class SchoolGroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    filter_horizontal = ('schools', 'admins')
