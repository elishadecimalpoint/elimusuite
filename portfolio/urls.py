from django.urls import path
from . import views

urlpatterns = [
    path('portfolios/', views.home, name='portfolio_home'),
    path('portfolios/add/', views.add, name='portfolio_add'),
    path('portfolios/learner/<int:pk>/', views.learner, name='portfolio_learner'),
    path('portfolios/learner/<int:pk>/pdf/', views.pdf, name='portfolio_pdf'),
    path('portfolios/item/<int:pk>/delete/', views.delete, name='portfolio_delete'),
    path('portfolios/file/<int:pk>/', views.file_view, name='portfolio_file'),
]
