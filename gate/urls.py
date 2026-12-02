from django.urls import path
from . import views

urlpatterns = [
    path('gate/', views.desk, name='gate_desk'),
    path('gate/sync/', views.sync, name='gate_sync'),
    path('gate/register/', views.today, name='gate_today'),
    path('gate/settings/', views.settings_view, name='gate_settings'),
    path('gate/cards/', views.cards_page, name='gate_cards_page'),
    path('gate/cards.pdf', views.cards, name='gate_cards'),
]
