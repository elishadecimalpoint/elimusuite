from django.urls import path
from . import views_attendance as va, views_content as vc, views_tools as vt

urlpatterns = [
    path('teaching/lesson-attendance/', va.lesson_attendance_home, name='lesson_attendance_home'),
    path('teaching/lesson-attendance/report/', va.lesson_attendance_report, name='lesson_attendance_report'),
    path('teaching/lesson-attendance/<int:lesson_id>/<str:date>/', va.lesson_register, name='lesson_register'),
    path('teaching/coverage/', va.coverage_home, name='coverage_home'),
    path('teaching/coverage/overview/', va.coverage_overview, name='coverage_overview'),
    path('teaching/comment-bank/', vc.comment_bank, name='comment_bank'),
    path('teaching/comment-bank/suggest/', vc.comment_bank_suggest, name='comment_bank_suggest'),
    path('teaching/badges/', vc.badges_home, name='badges_home'),
    path('teaching/badges/award/', vc.badge_award, name='badge_award'),
    path('teaching/badges/awards/', vc.badge_awards, name='badge_awards'),
    path('teaching/lessons/', vc.packaged_lessons, name='packaged_lessons'),
    path('teaching/lessons/<int:pk>/', vc.packaged_lesson, name='packaged_lesson'),
    path('teaching/tools/', vt.learning_tools, name='learning_tools'),
    path('teaching/tools/<slug:key>/', vt.learning_tool, name='learning_tool'),
    path('teaching/tutor-chats/', vt.tutor_chats, name='tutor_chats'),
    path('teaching/tutor-chats/<int:pk>/', vt.tutor_chat_staff, name='tutor_chat_staff'),
    path('portal/lessons/', vc.portal_lessons, name='portal_lessons'),
    path('portal/lessons/<int:pk>/<int:student_id>/', vc.portal_lesson, name='portal_lesson'),
    path('portal/badges/', vc.portal_badges, name='portal_badges'),
    path('portal/tools/', vt.portal_tools, name='portal_tools'),
    path('portal/tutor/', vt.portal_tutor, name='portal_tutor'),
    path('portal/tutor/<int:pk>/', vt.portal_tutor, name='portal_tutor_chat'),
    path('portal/tutor/<int:pk>/read/', vt.tutor_chat_view, name='tutor_chat_view'),
]
