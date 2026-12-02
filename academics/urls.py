from django.urls import path

from . import views_reports as r, views_exams as e, views_ai as ai

urlpatterns = [
    # Report cards
    path('report-cards/', r.report_card_list, name='report_card_list'),
    path('report-cards/generate/', r.report_card_generate, name='report_card_generate'),
    path('report-cards/class-teacher/', r.class_teacher_assign, name='class_teacher_assign'),
    path('report-cards/bulk-publish/', r.report_card_bulk_publish, name='report_card_bulk_publish'),
    path('report-cards/<int:pk>/', r.report_card_edit, name='report_card_edit'),
    path('report-cards/<int:pk>/pdf/', r.report_card_pdf, name='report_card_pdf'),
    path('verify/<str:code>/', r.report_card_verify, name='report_card_verify'),
    path('verify/<str:code>/pdf/', r.report_card_public_pdf, name='report_card_public_pdf'),
    path('portal/report-cards/', r.portal_report_cards, name='portal_report_cards'),
    path('portal/report-cards/<int:pk>/pdf/', r.portal_report_card_pdf, name='portal_report_card_pdf'),
    # Online exams (staff)
    path('online-exams/', e.exam_list, name='exam_list'),
    path('online-exams/new/', e.exam_edit, name='exam_create'),
    path('online-exams/<int:pk>/edit/', e.exam_edit, name='exam_edit'),
    path('online-exams/<int:pk>/status/', e.exam_status, name='exam_status'),
    path('online-exams/<int:pk>/json/', e.exam_json_import, name='exam_json_import'),
    path('online-exams/<int:pk>/ai-draft/', ai.exam_ai_draft, name='exam_ai_draft'),
    path('online-exams/<int:pk>/results/', e.exam_results, name='exam_results'),
    path('online-exams/<int:exam_pk>/questions/new/', e.question_save, name='question_create'),
    path('online-exams/<int:exam_pk>/questions/<int:pk>/', e.question_save, name='question_save'),
    path('online-exams/<int:exam_pk>/questions/<int:pk>/<str:action>/', e.question_action, name='question_action'),
    path('online-exams/attempts/<int:pk>/mark/', e.attempt_mark, name='attempt_mark'),
    # Online exams (learners)
    path('portal/exams/', e.learner_exam_list, name='learner_exam_list'),
    path('portal/exams/<int:pk>/start/', e.learner_exam_start, name='learner_exam_start'),
    path('portal/exams/attempts/<int:pk>/', e.learner_exam_take, name='learner_exam_take'),
    path('portal/exams/attempts/<int:pk>/result/', e.learner_exam_result, name='learner_exam_result'),
    # AI drafting desk
    path('ai-drafting/', ai.ai_drafting, name='ai_drafting'),
]

from . import views_teaching as t  # noqa: E402

urlpatterns += [
    path('curriculum/', t.curriculum_home, name='curriculum_home'),
    path('curriculum/import/', t.curriculum_import, name='curriculum_import'),
    path('curriculum/<str:kind>/add/', t.curriculum_add, name='curriculum_add'),
    path('curriculum/<str:kind>/<int:pk>/delete/', t.curriculum_delete, name='curriculum_delete'),
    path('lesson-plans/', t.lessonplan_list, name='lessonplan_list'),
    path('lesson-plans/new/', t.lessonplan_edit, name='lessonplan_create'),
    path('lesson-plans/<int:pk>/', t.lessonplan_detail, name='lessonplan_detail'),
    path('lesson-plans/<int:pk>/edit/', t.lessonplan_edit, name='lessonplan_edit'),
    path('class-work/', t.classwork_list, name='classwork_list'),
    path('class-work/<int:pk>/', t.classwork_detail, name='classwork_detail'),
    path('class-work/<int:pk>/delete/', t.classwork_delete, name='classwork_delete'),
    path('class-work/<int:pk>/file/', t.classwork_file, name='classwork_file'),
    path('class-work/submissions/<int:pk>/file/', t.submission_file, name='submission_file'),
    path('portal/class-work/', t.portal_classwork, name='portal_classwork'),
    path('portal/class-work/<int:pk>/', t.portal_classwork_submit, name='portal_classwork_submit'),
]
