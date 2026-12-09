from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.SewaLinkLoginView.as_view(), name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('account/', views.account_view, name='account'),
    path('profile/', views.handyman_profile_view, name='profile'),
    path('toggle-availability/', views.toggle_availability_view, name='toggle_availability'),
]
