from django.urls import path
from . import views

urlpatterns = [
    path('stores/', views.home, name='stores_home'),
    path('stores/add-list/', views.add_list, name='stores_add_list'),
    path('stores/items/<int:pk>/', views.item, name='stores_item'),
    path('stores/movements/', views.movements, name='stores_movements'),
]
