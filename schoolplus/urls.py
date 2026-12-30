from django.urls import path
from . import views_learner as vl
from . import views_misc as vm
from . import views_elearning as ve
from . import views_analytics as va
from . import views_homework as vh
from . import views_targets as vt
from . import views_idcards as vi
from . import views_approvals as vap
from . import views_forecast as vf

urlpatterns = [
    path('students/<int:pk>/profile/', vl.learner_profile, name='learner_profile'),
    path('students/documents/<int:pk>/', vl.learner_doc, name='learner_doc'),
    path('students/documents/<int:pk>/delete/', vl.learner_doc_delete, name='learner_doc_delete'),
    path('students/mentions/', vl.my_mentions, name='my_mentions'),
    path('students/alumni/', vl.alumni, name='alumni_list'),
    path('students/leaving/', vl.leaving_list, name='leaving_list'),
    path('students/<int:pk>/leaving/start/', vl.leaving_start, name='leaving_start'),
    path('students/leaving/<int:pk>/', vl.leaving_edit, name='leaving_edit'),
    path('students/leaving/<int:pk>/certificate.pdf', vl.leaving_certificate, name='leaving_certificate'),
    path('academics/optional-subjects/', vl.optional_subjects, name='optional_subjects'),
    path('staff/attendance/', vm.staff_attendance, name='staff_attendance'),
    path('staff/attendance/report/', vm.staff_attendance_report, name='staff_attendance_report'),
    path('gate/visitors/', vm.visitors_home, name='visitors_home'),
    path('gate/visitors/<int:pk>/out/', vm.visitor_out, name='visitor_out'),
    path('school/website/', vm.site_settings, name='site_settings'),
    path('school/website/news/', vm.site_news, name='site_news'),
    path('school/website/news/<int:pk>/delete/', vm.site_post_delete, name='site_post_delete'),
    path('site/<str:code>/', vm.public_site, name='public_site'),
    path('school/automations/', vm.automations_home, name='automations_home'),
    path('school/automations/<int:pk>/toggle/', vm.automation_toggle, name='automation_toggle'),
    path('school/automations/<int:pk>/run/', vm.automation_run, name='automation_run'),
    path('school/automations/<int:pk>/delete/', vm.automation_delete, name='automation_delete'),
    path('elearning/live/', ve.live_classes, name='live_classes'),
    path('elearning/live/<int:pk>/delete/', ve.live_delete, name='live_delete'),
    path('elearning/materials/', ve.materials, name='materials'),
    path('elearning/materials/<int:pk>/delete/', ve.material_delete, name='material_delete'),
    path('elearning/materials/<int:pk>/file/', ve.material_file, name='material_file'),
    path('elearning/materials/<int:pk>/read/', ve.material_view, name='material_view'),
    path('portal/elearning/', ve.portal_elearning, name='portal_elearning'),
    path('analytics/heatmap/', va.heatmap, name='analytics_heatmap'),
    path('ask/', va.ask_page, name='ask'),
    path('teaching/homework/', vh.homework_list, name='homework_list'),
    path('teaching/homework/<int:pk>/', vh.homework_detail, name='homework_detail'),
    path('teaching/homework/<int:pk>/delete/', vh.homework_delete, name='homework_delete'),
    path('teaching/homework/<int:pk>/worksheet/', vh.homework_attachment, name='homework_attachment'),
    path('teaching/homework/work/<int:pk>/file/', vh.homework_sub_file, name='homework_sub_file'),
    path('portal/homework/', vh.portal_homework, name='portal_homework'),
    path('portal/homework/<int:pk>/<int:student_pk>/', vh.portal_homework_submit, name='portal_homework_submit'),
    path('analytics/targets/', vt.targets_home, name='targets_home'),
    path('analytics/targets/compare/', vt.targets_compare, name='targets_compare'),
    path('people/id-cards/', vi.id_cards_page, name='id_cards_page'),
    path('people/id-cards.pdf', vi.id_card_pdf, name='id_card_pdf'),
    path('approvals/', vap.approvals_inbox, name='approvals_inbox'),
    path('finance/forecast/', vf.cashflow_forecast, name='cashflow_forecast'),
]
