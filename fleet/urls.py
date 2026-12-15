from django.urls import path
from . import views

urlpatterns = [
    path('finance/vehicles/', views.fleet_home, name='fleet_home'),
    path('finance/vehicles/new/', views.fleet_vehicle_edit, name='fleet_vehicle_create'),
    path('finance/vehicles/<int:pk>/', views.fleet_vehicle_detail, name='fleet_vehicle_detail'),
    path('finance/vehicles/<int:pk>/edit/', views.fleet_vehicle_edit, name='fleet_vehicle_edit'),
    path('finance/vehicles/costs/', views.fleet_costs, name='fleet_costs'),
    path('finance/vehicles/costs/new/', views.fleet_cost_create, name='fleet_cost_create'),
    path('finance/vehicles/income/', views.fleet_income_list, name='fleet_income_list'),
    path('finance/vehicles/income/new/', views.fleet_income_create, name='fleet_income_create'),
]
