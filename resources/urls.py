from django.urls import path


from . import views as v, manage_views as mv

urlpatterns = [
    path('resources/', v.home, name='resource_home'),
    path('resources/browse/', v.browse, name='resource_browse'),
    path('resources/type/<str:rtype>/', v.browse, name='resource_type'),
    path('resources/level/<str:level>/', v.browse, name='resource_level'),
    path('resources/level/<str:level>/<str:rtype>/', v.browse, name='resource_level_type'),
    path('resources/c/<slug:slug>/', v.collection, name='resource_collection'),
    path('resources/file/<int:pk>/download/', v.download, name='resource_download'),
    path('resources/manage/', mv.manage_home, name='resource_manage'),
    path('resources/manage/new/', mv.collection_edit, name='resource_manage_new'),
    path('resources/manage/<int:pk>/', mv.collection_edit, name='resource_manage_edit'),
    path('resources/manage/members/', mv.members, name='resource_members'),
    path('membership/', v.account, name='resource_account'),
    path('membership/join/', v.join, name='resource_join'),
    path('membership/payment/<int:pk>/', v.payment, name='resource_payment'),
    path('membership/password/', v.password_change, name='resource_password'),
    path('membership/recover/', v.recover, name='resource_recover'),
    path('payments/library/<str:token>/', v.mpesa_callback, name='resource_mpesa_callback'),
]
