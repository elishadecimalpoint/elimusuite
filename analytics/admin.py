from django.contrib import admin

from .models import GradingScheme, GradeBandDef, AnalyticsSettings, SubjectAllocation, PerformanceTarget


class BandInline(admin.TabularInline):
    model = GradeBandDef
    extra = 0


@admin.register(GradingScheme)
class GradingSchemeAdmin(admin.ModelAdmin):
    list_display = ['name', 'preset', 'school']
    inlines = [BandInline]


admin.site.register([AnalyticsSettings, SubjectAllocation, PerformanceTarget])
