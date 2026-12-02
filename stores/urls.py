from django.urls import path
from . import views

urlpatterns = [
    path('stores/', views.home, name='stores_home'),
    path('stores/items/<int:pk>/', views.item, name='stores_item'),
    path('stores/movements/', views.movements, name='stores_movements'),
]
