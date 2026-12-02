from django.urls import path
from . import views

urlpatterns = [
    path('transport/route-charges/', views.routes, name='tr_routes'),
    path('transport/riders/', views.learners, name='tr_learners'),
]
