from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    BidDetailView,
    HandymanProfileDetailView,
    HandymanProfileListView,
    MeView,
    MyHandymanProfileView,
    PaymentDetailView,
    PaymentListView,
    ServiceRequestViewSet,
    api_root,
    toggle_availability_api,
)

router = DefaultRouter()
router.register(r'requests', ServiceRequestViewSet, basename='api-request')

urlpatterns = [
    path('', api_root, name='api-root'),
    path('', include(router.urls)),
    path('me/', MeView.as_view(), name='api-me'),
    path('handymen/', HandymanProfileListView.as_view(), name='api-handyman-list'),
    path('handymen/me/', MyHandymanProfileView.as_view(), name='api-handyman-me'),
    path('handymen/me/availability/', toggle_availability_api, name='api-handyman-availability'),
    path('handymen/<int:pk>/', HandymanProfileDetailView.as_view(), name='api-handyman-detail'),
    path('bids/<int:pk>/', BidDetailView.as_view(), name='api-bid-detail'),
    path('payments/', PaymentListView.as_view(), name='api-payment-list'),
    path('payments/<int:pk>/', PaymentDetailView.as_view(), name='api-payment-detail'),
]
