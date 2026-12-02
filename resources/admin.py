from django.contrib import admin

from .models import Collection, ResourceFile, MembershipPlan, Membership, MembershipPayment, SchoolLicence, LibrarySettings


class FileInline(admin.TabularInline):
    model = ResourceFile
    extra = 0
    fields = ['title', 'subject', 'kind', 'file', 'external_url', 'free_preview', 'download_count']
    readonly_fields = ['download_count']


@admin.register(Collection)
class CollectionAdmin(admin.ModelAdmin):
    list_display = ['title', 'rtype', 'level', 'year', 'term', 'access', 'school', 'published', 'view_count']
    list_filter = ['rtype', 'level', 'year', 'access', 'published']
    search_fields = ['title', 'subject']
    inlines = [FileInline]


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ['user', 'plan', 'starts_at', 'expires_at', 'amount', 'mpesa_receipt', 'source']
    search_fields = ['user__username', 'user__email', 'phone', 'mpesa_receipt']


admin.site.register([MembershipPlan, MembershipPayment, SchoolLicence, LibrarySettings])
