from decimal import Decimal, InvalidOperation
import uuid

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import generics, permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import HandymanProfile, User
from services.geo import haversine_km
from services.models import Bid, Payment, Review, ServiceRequest
from services.services import (
    accept_estimate,
    accept_request,
    cancel_request,
    complete_request,
    hold_payment,
    place_estimate,
    release_payment,
    reject_bid,
    start_request,
    submit_review,
    withdraw_bid,
)
from services.esewa import (
    EsewaVerificationError,
    build_esewa_form_payload,
    verify_and_complete_esewa_payment,
)

from .permissions import IsCustomer, IsHandyman
from .serializers import (
    BidSerializer, HandymanProfileSerializer,
    HandymanProfileUpdateSerializer, PaymentSerializer, PlaceEstimateSerializer,
    ReviewCreateSerializer, ReviewSerializer,
    ServiceRequestCreateSerializer, ServiceRequestSerializer,
    UserSerializer,
)


def _error_response(exc, default_status=status.HTTP_400_BAD_REQUEST):
    if isinstance(exc, PermissionDenied):
        return Response({'detail': str(exc)}, status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, ValidationError):
        detail = exc.messages if hasattr(exc, 'messages') else [str(exc)]
        return Response({'detail': detail if len(detail) > 1 else detail[0]}, status=default_status)
    return Response({'detail': str(exc)}, status=default_status)


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user, context={'request': request}).data)


class HandymanProfileListView(generics.ListAPIView):
    queryset = HandymanProfile.objects.select_related('user').all().order_by('-is_available', 'user__first_name')
    serializer_class = HandymanProfileSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = super().get_queryset()
        skill = self.request.query_params.get('skill')
        available = self.request.query_params.get('available')
        if skill:
            qs = qs.filter(skills__icontains=skill.strip())
        if available is not None:
            qs = qs.filter(is_available=available.lower() in ('1', 'true', 'yes'))
        return qs


class HandymanProfileDetailView(generics.RetrieveAPIView):
    queryset = HandymanProfile.objects.select_related('user')
    serializer_class = HandymanProfileSerializer
    permission_classes = [permissions.AllowAny]


class MyHandymanProfileView(generics.RetrieveUpdateAPIView):
    permission_classes = [permissions.IsAuthenticated, IsHandyman]

    def get_object(self):
        return get_object_or_404(HandymanProfile, user=self.request.user)

    def get_serializer_class(self):
        if self.request.method in ('PUT', 'PATCH'):
            return HandymanProfileUpdateSerializer
        return HandymanProfileSerializer

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        return Response(HandymanProfileSerializer(instance, context={'request': request}).data)


class ServiceRequestViewSet(viewsets.ModelViewSet):
    queryset = ServiceRequest.objects.select_related('customer', 'assigned_handyman', 'assigned_handyman__user').order_by('-created_at')
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]

    def get_serializer_class(self):
        if self.action == 'create':
            return ServiceRequestCreateSerializer
        return ServiceRequestSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        mine = self.request.query_params.get('mine')
        status_param = self.request.query_params.get('status')
        skill = self.request.query_params.get('skill')
        if status_param:
            qs = qs.filter(status=status_param.upper())
        if skill:
            qs = qs.filter(skill_type__icontains=skill.strip())
        user = self.request.user
        if mine and user.is_authenticated:
            if user.is_customer:
                qs = qs.filter(customer=user)
            elif user.is_handyman:
                profile = HandymanProfile.objects.filter(user=user).first()
                if profile:
                    qs = qs.filter(Q(status=ServiceRequest.Status.OPEN) | Q(assigned_handyman=profile))
                else:
                    qs = qs.none()
        elif not (user.is_authenticated and user.is_staff):
            # Public/read access: show open requests; authenticated users can also see own/assigned.
            if user.is_authenticated and user.is_customer:
                qs = qs.filter(Q(status=ServiceRequest.Status.OPEN) | Q(customer=user))
            elif user.is_authenticated and user.is_handyman:
                profile = HandymanProfile.objects.filter(user=user).first()
                if profile:
                    qs = qs.filter(Q(status=ServiceRequest.Status.OPEN) | Q(assigned_handyman=profile))
                else:
                    qs = qs.filter(status=ServiceRequest.Status.OPEN)
            else:
                qs = qs.filter(status=ServiceRequest.Status.OPEN)
        return qs

    def perform_create(self, serializer):
        serializer.save(customer=self.request.user)

    def create(self, request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_customer:
            return Response({'detail': 'Only customers can create service requests.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.perform_create(serializer)
        out = ServiceRequestSerializer(serializer.instance, context={'request': request})
        return Response(out.data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, *args, **kwargs):
        obj = self.get_object()
        if not request.user.is_authenticated:
            return Response({'detail': 'Authentication required.'}, status=status.HTTP_401_UNAUTHORIZED)
        if obj.customer != request.user and not request.user.is_staff:
            if not (request.user.is_handyman and obj.assigned_handyman and obj.assigned_handyman.user == request.user):
                # Allow handymen to view OPEN requests; block others.
                if not (request.user.is_handyman and obj.status == ServiceRequest.Status.OPEN):
                    return Response({'detail': 'You do not have permission to view this request.'}, status=status.HTTP_403_FORBIDDEN)
        return Response(ServiceRequestSerializer(obj, context={'request': request}).data)

    def update(self, request, *args, **kwargs):
        return Response({'detail': 'Service requests cannot be edited via API; use workflow actions.'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        return Response({'detail': 'Service requests cannot be deleted via API.'}, status=status.HTTP_405_METHOD_NOT_ALLOWED)

    def _get_owned_request(self, request, pk):
        sr = get_object_or_404(ServiceRequest, pk=pk)
        return sr

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated])
    def accept(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        try:
            sr = accept_request(request_id=sr.pk, handyman=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(ServiceRequestSerializer(sr, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated])
    def start(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        try:
            sr = start_request(request_id=sr.pk, handyman=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(ServiceRequestSerializer(sr, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated])
    def complete(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        try:
            sr = complete_request(request_id=sr.pk, actor=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(ServiceRequestSerializer(sr, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated])
    def cancel(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        try:
            sr = cancel_request(request_id=sr.pk, actor=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(ServiceRequestSerializer(sr, context={'request': request}).data)

    @action(detail=True, methods=['get', 'post'], permission_classes=[permissions.IsAuthenticated])
    def review(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        if request.method == 'GET':
            can_view = (
                request.user == sr.customer
                or request.user.is_staff
                or (
                    request.user.is_handyman
                    and sr.assigned_handyman is not None
                    and sr.assigned_handyman.user_id == request.user.id
                )
            )
            if not can_view:
                return Response(
                    {'detail': 'You do not have permission to view this review.'},
                    status=status.HTTP_403_FORBIDDEN,
                )
            review = (
                Review.objects.filter(request=sr)
                .select_related('customer', 'handyman', 'handyman__user')
                .first()
            )
            if review is None:
                return Response(
                    {'detail': 'No review has been submitted for this request.'},
                    status=status.HTTP_404_NOT_FOUND,
                )
            return Response(ReviewSerializer(review, context={'request': request}).data)

        serializer = ReviewCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            review = submit_review(
                request_id=sr.pk,
                customer=request.user,
                rating=serializer.validated_data['rating'],
                comment=serializer.validated_data.get('comment', ''),
            )
        except Exception as exc:
            return _error_response(exc)
        return Response(
            ReviewSerializer(review, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=['get', 'post'], permission_classes=[permissions.IsAuthenticated])
    def bids(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        # Allow request owner and handymen to see bids (owner sees all; handyman sees own + all on detail).
        if sr.customer != request.user and not request.user.is_staff and not request.user.is_handyman:
            return Response({'detail': 'Not allowed.'}, status=status.HTTP_403_FORBIDDEN)
        if request.method == 'GET':
            bids = sr.bids.select_related('handyman', 'handyman__user').order_by('-created_at')
            if request.user.is_handyman and not request.user.is_staff:
                bids = bids.filter(handyman__user=request.user)
            return Response(BidSerializer(bids, many=True, context={'request': request}).data)
        # POST = place estimate
        if not request.user.is_handyman:
            return Response({'detail': 'Only handymen can place estimates.'}, status=status.HTTP_403_FORBIDDEN)
        serializer = PlaceEstimateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            bid = place_estimate(
                request_id=sr.pk,
                handyman=request.user,
                price=str(serializer.validated_data['price']),
                reasoning=serializer.validated_data.get('reasoning', ''),
            )
        except Exception as exc:
            return _error_response(exc)
        return Response(BidSerializer(bid, context={'request': request}).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='bids/(?P<bid_id>[^/.]+)/accept')
    def accept_bid_action(self, request, pk=None, bid_id=None):
        sr = self._get_owned_request(request, pk)
        bid = get_object_or_404(Bid, pk=bid_id, request=sr)
        try:
            sr = accept_estimate(bid_id=bid.pk, customer=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(ServiceRequestSerializer(sr, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='bids/(?P<bid_id>[^/.]+)/reject')
    def reject_bid_action(self, request, pk=None, bid_id=None):
        sr = self._get_owned_request(request, pk)
        bid = get_object_or_404(Bid, pk=bid_id, request=sr)
        try:
            bid = reject_bid(bid_id=bid.pk, customer=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(BidSerializer(bid, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='bids/(?P<bid_id>[^/.]+)/withdraw')
    def withdraw_bid_action(self, request, pk=None, bid_id=None):
        sr = self._get_owned_request(request, pk)
        bid = get_object_or_404(Bid, pk=bid_id, request=sr)
        try:
            bid = withdraw_bid(bid_id=bid.pk, handyman=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response(BidSerializer(bid, context={'request': request}).data)

    @action(detail=True, methods=['get'], permission_classes=[permissions.IsAuthenticated])
    def payments(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        if sr.customer != request.user and not request.user.is_staff:
            # allow assigned handyman to see
            if not (request.user.is_handyman and sr.assigned_handyman and sr.assigned_handyman.user == request.user):
                return Response({'detail': 'Not allowed.'}, status=status.HTTP_403_FORBIDDEN)
        qs = sr.payments.order_by('-created_at')
        return Response(PaymentSerializer(qs, many=True, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='payments/initiate')
    def payment_initiate(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        if sr.customer != request.user:
            return Response({'detail': 'Only the request owner can pay.'}, status=status.HTTP_403_FORBIDDEN)
        if sr.status not in (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.COMPLETED):
            return Response({'detail': 'Payment is only available for assigned or completed requests.'}, status=status.HTTP_400_BAD_REQUEST)

        latest_accepted_bid = sr.bids.filter(status=Bid.Status.ACCEPTED).order_by('-updated_at', '-created_at').first()
        if latest_accepted_bid and latest_accepted_bid.price is not None and latest_accepted_bid.price > 0:
            amount = latest_accepted_bid.price
        elif sr.initial_price is not None and sr.initial_price > 0:
            amount = sr.initial_price
        else:
            rate = sr.assigned_handyman.hourly_rate if sr.assigned_handyman else None
            if rate is None or rate <= 0:
                return Response({'detail': 'Unable to determine a valid payment amount for this request.'}, status=status.HTTP_400_BAD_REQUEST)
            amount = rate

        if sr.payments.filter(status__in=[Payment.Status.SUCCESS, Payment.Status.HELD]).exists():
            return Response({'detail': 'This request already has a successful or held payment.'}, status=status.HTTP_400_BAD_REQUEST)

        payment = Payment.objects.create(request=sr, provider=Payment.Provider.ESEWA, amount=amount, status=Payment.Status.PENDING)
        transaction_uuid = f'REQ-{sr.id}-{payment.id}-{uuid.uuid4().hex[:8]}'
        payment.session_id = transaction_uuid
        payment.save(update_fields=['session_id', 'updated_at'])

        success_url = request.build_absolute_uri(reverse('services:payment_callback'))
        failure_url = request.build_absolute_uri(reverse('services:payment_failure', args=[payment.id]))
        payload = build_esewa_form_payload(
            transaction_uuid=transaction_uuid,
            amount=payment.amount,
            success_url=success_url,
            failure_url=failure_url,
        )

        return Response({
            'payment': PaymentSerializer(payment, context={'request': request}).data,
            'form_url': payload['form_url'],
            'form_fields': payload['fields'],
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='payments/verify')
    def payment_verify(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        if sr.customer != request.user:
            return Response({'detail': 'Only the request owner can verify payment.'}, status=status.HTTP_403_FORBIDDEN)
        encoded_data = request.data.get('data', '')
        try:
            payment = verify_and_complete_esewa_payment(encoded_data, expected_request_id=sr.id)
        except EsewaVerificationError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'detail': 'eSewa payment verified.',
            'payment': PaymentSerializer(payment, context={'request': request}).data,
        })

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='payments/hold')
    def payment_hold(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        try:
            payment = hold_payment(request_id=sr.pk, customer=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response({
            'detail': 'Payment held.',
            'payment': PaymentSerializer(payment, context={'request': request}).data,
        })

    @action(detail=True, methods=['post'], permission_classes=[permissions.IsAuthenticated], url_path='payments/release')
    def payment_release(self, request, pk=None):
        sr = self._get_owned_request(request, pk)
        payment = (
            sr.payments.filter(status=Payment.Status.HELD)
            .order_by('-created_at')
            .first()
        )
        if payment is None:
            return Response(
                {'detail': 'No held payment found for this request.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            payment = release_payment(payment_id=payment.pk, customer=request.user)
        except Exception as exc:
            return _error_response(exc)
        return Response({
            'detail': 'Payment released.',
            'payment': PaymentSerializer(payment, context={'request': request}).data,
        })


class BidDetailView(generics.RetrieveAPIView):
    queryset = Bid.objects.select_related('request', 'handyman', 'handyman__user', 'request__customer')
    serializer_class = BidSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        bid = super().get_object()
        user = self.request.user
        if bid.request.customer == user or bid.handyman.user == user or user.is_staff:
            return bid
        raise PermissionDenied('You do not have permission to view this bid.')


class PaymentListView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = Payment.objects.select_related('request', 'request__customer').order_by('-created_at')
        if user.is_staff:
            return qs
        if user.is_customer:
            return qs.filter(request__customer=user)
        if user.is_handyman:
            return qs.filter(request__assigned_handyman__user=user)
        return qs.none()


class PaymentDetailView(generics.RetrieveAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = Payment.objects.select_related('request', 'request__customer')
        if user.is_staff:
            return qs
        if user.is_customer:
            return qs.filter(request__customer=user)
        if user.is_handyman:
            return qs.filter(request__assigned_handyman__user=user)
        return qs.none()

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.reverse import reverse as drf_reverse

from accounts.models import HandymanProfile
from .serializers import HandymanProfileSerializer

@api_view(["GET"])
@permission_classes([AllowAny])
def api_root(request, format=None):
    return Response({
        "me": drf_reverse("api-me", request=request, format=format),
        "requests": drf_reverse("api-request-list", request=request, format=format),
        "handymen": drf_reverse("api-handyman-list", request=request, format=format),
        "my_handyman_profile": drf_reverse("api-handyman-me", request=request, format=format),
        "payments": drf_reverse("api-payment-list", request=request, format=format),
        "auth": {
            "login": drf_reverse("rest_framework:login", request=request, format=format),
            "logout": drf_reverse("rest_framework:logout", request=request, format=format),
        },
    })


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def toggle_availability_api(request):
    if not request.user.is_handyman:
        return Response({"detail": "Only handymen can toggle availability."}, status=403)
    profile = HandymanProfile.objects.filter(user=request.user).first()
    if not profile:
        return Response({"detail": "Handyman profile not found."}, status=404)
    profile.is_available = not profile.is_available
    profile.save(update_fields=["is_available"])
    return Response({"is_available": profile.is_available, "profile": HandymanProfileSerializer(profile, context={"request": request}).data})
