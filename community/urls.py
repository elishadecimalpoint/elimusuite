from django.urls import path

from . import views as v

urlpatterns = [
    path('apply/<int:school_id>/', v.public_apply, name='public_apply'),
    path('admissions/', v.admission_list, name='admission_list'),
    path('admissions/new/', v.admission_create, name='admission_create'),
    path('admissions/<int:pk>/', v.admission_detail, name='admission_detail'),
    path('admissions/<int:pk>/action/', v.admission_action, name='admission_action'),
    path('admissions/<int:pk>/file/<str:which>/', v.admission_file, name='admission_file'),
    path('leave/', v.leave_list, name='leave_list'),
    path('leave/<int:pk>/decide/', v.leave_decide, name='leave_decide'),
    path('leave/<int:pk>/cancel/', v.leave_cancel, name='leave_cancel'),
    path('leave/types/', v.leave_type_add, name='leave_type_add'),
    path('leave/<int:pk>/document/', v.leave_file, name='leave_file'),
    path('messages/', v.message_inbox, name='message_inbox'),
    path('messages/new/', v.message_new, name='message_new'),
    path('messages/<int:pk>/', v.message_thread, name='message_thread'),
    path('facilities/', v.facility_list, name='facility_list'),
    path('facilities/bookings/<int:pk>/cancel/', v.booking_cancel, name='booking_cancel'),
    path('facilities/issues/<int:pk>/', v.facility_issue_update, name='facility_issue_update'),
    path('calendar/', v.calendar_home, name='calendar_home'),
    path('calendar/events/<int:pk>/delete/', v.event_delete, name='event_delete'),
]
