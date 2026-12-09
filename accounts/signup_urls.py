from django.urls import path

from . import views

app_name = 'signup'

urlpatterns = [
    path('', views.signup_start_view, name='start'),
    path('handyman/general/', views.handyman_general_view, name='handyman_general'),
    path('handyman/address/', views.handyman_address_view, name='handyman_address'),
    path('handyman/documents/', views.handyman_documents_view, name='handyman_documents'),
    path('handyman/overview/', views.handyman_overview_view, name='handyman_overview'),
    path('customer/general/', views.customer_general_view, name='customer_general'),
    path('customer/address/', views.customer_address_view, name='customer_address'),
    path('customer/overview/', views.customer_overview_view, name='customer_overview'),
]
