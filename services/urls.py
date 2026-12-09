from django.urls import path

from . import views
from reviews.views import submit_review_view

app_name = 'services'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('requests/new/', views.create_request_view, name='create_request'),
    path('requests/<int:pk>/', views.request_detail_view, name='request_detail'),
    path('requests/<int:pk>/accept/', views.accept_request_view, name='accept_request'),
    path('requests/<int:pk>/start/', views.start_request_view, name='start_request'),
    path('requests/<int:pk>/arrive/', views.arrive_request_view, name='arrive_request'),
    path('requests/<int:pk>/complete/', views.complete_request_view, name='complete_request'),
    path('requests/<int:pk>/cancel/', views.cancel_request_view, name='cancel_request'),
    path('requests/<int:pk>/bid/', views.place_bid_view, name='place_bid'),
    path('bids/<int:bid_id>/counter/', views.counter_offer_bid_view, name='counter_offer_bid'),
    path('bids/<int:bid_id>/accept-counter/', views.accept_counter_offer_view, name='accept_counter_offer'),
    path('bids/<int:bid_id>/reject-counter/', views.reject_counter_offer_view, name='reject_counter_offer'),
    path('bids/<int:bid_id>/accept/', views.accept_bid_view, name='accept_bid'),
    path('bids/<int:bid_id>/withdraw/', views.withdraw_bid_view, name='withdraw_bid'),
    path('bids/<int:bid_id>/reject/', views.reject_bid_view, name='reject_bid'),
    path('requests/<int:pk>/hold-payment/', views.hold_payment_view, name='hold_payment'),
    path('requests/<int:pk>/auto-assign/', views.auto_assign_request_view, name='auto_assign_request'),
    path('payments/<int:payment_id>/release/', views.release_payment_view, name='release_payment'),
    path('requests/<int:pk>/review/', submit_review_view, name='submit_review'),
    path('requests/<int:pk>/pay/', views.payment_initiate, name='payment_initiate'),
    path('payment/callback/', views.payment_callback, name='payment_callback'),
]
