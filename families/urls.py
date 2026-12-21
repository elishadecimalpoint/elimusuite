from django.urls import path
from . import views

urlpatterns = [
    path('families/meetings/', views.meetings_home, name='meetings_home'),
    path('families/meetings/<int:pk>/', views.meeting_detail, name='meeting_detail'),
    path('families/surveys/', views.surveys_home, name='surveys_home'),
    path('families/surveys/<int:pk>/', views.survey_detail, name='survey_detail'),
    path('families/consent-forms/', views.consents_home, name='consents_home'),
    path('families/consent-forms/<int:pk>/', views.consent_detail, name='consent_detail'),
    path('portal/meetings/', views.portal_meetings, name='portal_meetings'),
    path('portal/surveys/', views.my_surveys, name='portal_surveys'),
    path('surveys/mine/', views.my_surveys, name='my_surveys'),
    path('surveys/<int:pk>/answer/', views.survey_answer, name='survey_answer'),
    path('portal/consent-forms/', views.portal_consents, name='portal_consents'),
    path('portal/consent-forms/<int:pk>/<int:student_id>/', views.portal_consent_sign, name='portal_consent_sign'),
]
