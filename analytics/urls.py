from django.urls import path

from . import views as v, marks_views as mv

urlpatterns = [
    path('analytics/', v.home, name='analytics_home'),
    path('teaching-assignments/', v.teaching_assignments, name='teaching_assignments'),
    path('assessments/<int:pk>/enter/', mv.marks_entry, name='marks_entry'),
    path('analytics/exam/<int:pk>/', v.exam_analysis, name='analytics_exam'),
    path('analytics/exam/<int:pk>/slip/<int:sid>/', v.slip, name='analytics_slip'),
    path('analytics/student/<int:sid>/', v.student_view, name='analytics_student'),
    path('analytics/trends/', v.trends, name='analytics_trends'),
    path('analytics/planner/', v.planner, name='analytics_planner'),
    path('analytics/settings/', v.settings_view, name='analytics_settings'),
    path('portal/performance/', v.portal_performance, name='portal_performance'),
]
