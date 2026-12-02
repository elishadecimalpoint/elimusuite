from django.urls import path
from . import views, cover, browse

urlpatterns = [
    path('timetables/', views.tt_list, name='tt_list'),
    path('timetables/browse/', browse.tt_browse, name='tt_browse'),
    path('timetables/<int:pk>/load/', browse.tt_load, name='tt_load'),
    path('timetables/cover/', cover.cover_planner, name='tt_cover'),
    path('timetables/cover/slips.pdf', cover.cover_slips, name='tt_cover_slips'),
    path('timetables/mine/', views.my_timetable, name='my_timetable'),
    path('timetables/<int:pk>/setup/', views.tt_setup, name='tt_setup'),
    path('timetables/<int:pk>/generate/', views.tt_generate, name='tt_generate'),
    path('timetables/<int:pk>/view/', views.tt_view, name='tt_view'),
    path('timetables/<int:pk>/move/', views.tt_move, name='tt_move'),
    path('timetables/<int:pk>/slots/', views.tt_slots, name='tt_slots'),
    path('timetables/<int:pk>/place/', views.tt_place, name='tt_place'),
    path('timetables/<int:pk>/summary/', views.tt_summary, name='tt_summary'),
    path('timetables/<int:pk>/pdf/', views.tt_pdf, name='tt_pdf'),
    path('timetables/<int:pk>/publish/', views.tt_publish, name='tt_publish'),
]
