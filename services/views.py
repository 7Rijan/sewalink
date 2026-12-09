import os
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import HandymanProfile

from paymentsnp import Paymentsnp, to_paisa, Webhook, SignatureVerificationError

from .forms import ServiceRequestForm
from .geo import haversine_km
from .models import Bid, Payment, ServiceRequest
from .services import (
    accept_bid,
    accept_counter_offer,
    accept_request,
    arrive_request,
    auto_assign_request,
    cancel_request,
    complete_request,
    counter_offer_bid,
    expire_bids,
    hold_payment,
    place_bid,
    release_payment,
    reject_bid,
    reject_counter_offer,
    start_request,
    withdraw_bid,
)


def _has_coordinates(obj) -> bool:
    return obj.latitude is not None and obj.longitude is not None


def _build_skill_suggestions(profile: HandymanProfile) -> list[str]:
    seen = set()
    suggestions = []
    raw_skills = [s.strip() for s in profile.skills.split(',') if s.strip()]
    open_skill_types = list(
        ServiceRequest.objects.filter(status=ServiceRequest.Status.OPEN)
        .exclude(skill_type='')
        .values_list('skill_type', flat=True)
    )
    for item in raw_skills + open_skill_types:
        cleaned = item.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            suggestions.append(cleaned)
    return suggestions


def home_view(request):
    """Render role-appropriate homepage for handymen, customers, and visitors."""
    context = {
        'service_categories': [
            {'name': 'Plumbing', 'icon': 'plumbing', 'slug': 'Plumbing'},
            {'name': 'Electrical', 'icon': 'electrical', 'slug': 'Electrical'},
            {'name': 'Carpentry', 'icon': 'carpentry', 'slug': 'Carpentry'},
            {'name': 'Painting', 'icon': 'painting', 'slug': 'Painting'},
            {'name': 'Cleaning', 'icon': 'cleaning', 'slug': 'Cleaning'},
            {'name': 'Appliance Repair', 'icon': 'appliance', 'slug': 'Appliance Repair'},
            {'name': 'AC & Appliances', 'icon': 'ac', 'slug': 'AC Repair'},
            {'name': 'Computer Repair', 'icon': 'computer', 'slug': 'Computer Repair'},
        ],
        'featured_services': [
            {'name': 'Tap & Mixer Repair', 'category': 'Plumbing', 'price': 'From Rs 350', 'meta': 'Leakage / fitting'},
            {'name': 'Electrical Inspection', 'category': 'Electrical', 'price': 'From Rs 500', 'meta': 'Safety check'},
            {'name': 'Furniture Repair', 'category': 'Carpentry', 'price': 'Custom quote', 'meta': 'Doors / cabinets'},
            {'name': 'Computer Repair', 'category': 'Computer Repair', 'price': 'From Rs 300', 'meta': 'Laptop / desktop'},
        ],
    }

    if request.user.is_authenticated:
        if request.user.is_handyman:
            profile, _ = HandymanProfile.objects.get_or_create(user=request.user)
            skill_filter = request.GET.get('skill', '').strip()

            open_qs = ServiceRequest.objects.filter(
                status=ServiceRequest.Status.OPEN
            ).select_related('customer')
            if skill_filter:
                open_qs = open_qs.filter(
                    Q(skill_type__icontains=skill_filter)
                    | Q(title__icontains=skill_filter)
                    | Q(description__icontains=skill_filter)
                )

            open_requests = list(open_qs)
            handyman_has_coords = _has_coordinates(profile)

            for req in open_requests:
                if handyman_has_coords and _has_coordinates(req):
                    req.distance_km = round(
                        haversine_km(
                            profile.latitude,
                            profile.longitude,
                            req.latitude,
                            req.longitude,
                        ),
                        2,
                    )
                else:
                    req.distance_km = None

            if handyman_has_coords:
                open_requests.sort(
                    key=lambda req: (
                        req.distance_km is None,
                        req.distance_km if req.distance_km is not None else float('inf'),
                        -req.created_at.timestamp(),
                    )
                )

            open_requests_map_data = [
                {
                    'id': req.pk,
                    'title': req.title,
                    'skill_type': req.skill_type,
                    'location_text': req.location_text,
                    'preferred_date': req.preferred_date.isoformat(),
                    'distance_km': req.distance_km,
                    'latitude': req.latitude,
                    'longitude': req.longitude,
                    'detail_url': reverse('services:request_detail', args=[req.pk]),
                }
                for req in open_requests
                if _has_coordinates(req)
            ]

            my_jobs = list(
                ServiceRequest.objects.filter(assigned_handyman=profile)
                .select_related('customer')
            )
            active_statuses = {
                ServiceRequest.Status.ASSIGNED,
                ServiceRequest.Status.ARRIVED,
                ServiceRequest.Status.IN_PROGRESS,
            }
            accepted_jobs = [job for job in my_jobs if job.status in active_statuses]
            raw_skills = [s.strip() for s in profile.skills.split(',') if s.strip()]
            handyman_specialty = f'{raw_skills[0]} Specialist' if raw_skills else 'Service Provider'

            context.update(
                {
                    'handyman_dashboard': True,
                    'handyman_active_nav': 'home',
                    'handyman_profile': profile,
                    'handyman_specialty': handyman_specialty,
                    'open_requests_count': len(open_requests),
                    'handyman_has_coords': handyman_has_coords,
                    'handyman_coords': (
                        {
                            'latitude': profile.latitude,
                            'longitude': profile.longitude,
                            'location': profile.location or 'Your location',
                        }
                        if handyman_has_coords
                        else None
                    ),
                    'skill_filter': skill_filter,
                    'skill_suggestions': _build_skill_suggestions(profile),
                    'open_requests': open_requests,
                    'open_requests_map_data': open_requests_map_data,
                    'my_jobs': my_jobs,
                    'accepted_jobs': accepted_jobs,
                    'active_jobs_count': len(accepted_jobs),
                }
            )
        else:
            my_requests = list(
                ServiceRequest.objects.filter(customer=request.user)
                .select_related('assigned_handyman__user')
            )
            pending_requests = [
                req for req in my_requests
                if req.status in {ServiceRequest.Status.OPEN, ServiceRequest.Status.ASSIGNED}
            ]
            context.update(
                {
                    'customer_dashboard': True,
                    'customer_active_nav': 'home',
                    'my_requests': my_requests,
                    'pending_requests': pending_requests,
                    'pending_requests_count': len(pending_requests),
                }
            )

    return render(request, 'services/home.html', context)


def request_detail_view(request, pk: int):
    """Show full details and a Leaflet map for a single ServiceRequest."""
    service_request = get_object_or_404(
        ServiceRequest.objects.select_related('customer', 'assigned_handyman__user'),
        pk=pk,
    )

    is_owner = service_request.customer_id == request.user.id
    if request.user.is_handyman:
        profile, _ = HandymanProfile.objects.get_or_create(user=request.user)
        can_view = (
            service_request.status == ServiceRequest.Status.OPEN
            or (
                service_request.assigned_handyman is not None
                and service_request.assigned_handyman_id == profile.id
            )
        )
    else:
        profile = None
        can_view = is_owner

    if not can_view:
        raise PermissionDenied('You do not have permission to view this service request.')

    distance_km = None
    if profile and _has_coordinates(profile) and _has_coordinates(service_request):
        distance_km = round(
            haversine_km(
                profile.latitude,
                profile.longitude,
                service_request.latitude,
                service_request.longitude,
            ),
            2,
        )

    request_coords = (
        {
            'title': service_request.title,
            'location_text': service_request.location_text,
            'latitude': service_request.latitude,
            'longitude': service_request.longitude,
        }
        if _has_coordinates(service_request)
        else None
    )

    has_successful_payment = service_request.payments.filter(
        status=Payment.Status.SUCCESS
    ).exists()

    return render(
        request,
        'services/request_detail.html',
        {
            'service_request': service_request,
            'distance_km': distance_km,
            'request_coords': request_coords,
            'has_successful_payment': has_successful_payment,
        },
    )


@login_required
def create_request_view(request):
    """Allow a logged-in customer to create a new ServiceRequest."""
    if not request.user.is_customer:
        raise PermissionDenied('Only customer accounts can create service requests.')

    if request.method == 'POST':
        form = ServiceRequestForm(request.POST)
        if form.is_valid():
            service_request = form.save(commit=False)
            service_request.customer = request.user
            service_request.status = ServiceRequest.Status.OPEN
            service_request.save()
            messages.success(request, 'Your service request has been posted!')
            return redirect('services:request_detail', pk=service_request.pk)
    else:
        initial = {}
        skill_type = request.GET.get('skill_type', '').strip()
        if skill_type:
            initial['skill_type'] = skill_type[:100]
        form = ServiceRequestForm(initial=initial)

    pending_requests_count = ServiceRequest.objects.filter(
        customer=request.user,
        status__in=[ServiceRequest.Status.OPEN, ServiceRequest.Status.ASSIGNED],
    ).count()

    return render(
        request,
        'services/create_request.html',
        {
            'form': form,
            'customer_dashboard': True,
            'customer_active_nav': 'create_request',
            'pending_requests_count': pending_requests_count,
        },
    )


@login_required
@require_POST
def accept_request_view(request, pk: int):
    """Accept a service request via the service layer."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        accept_request(request_id=service_request.pk, handyman=request.user)
        messages.success(request, f'You accepted "{service_request.title}".')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:home')


@login_required
@require_POST
def start_request_view(request, pk: int):
    """Start an assigned service request via the service layer."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        start_request(request_id=service_request.pk, handyman=request.user)
        messages.success(request, f'Started "{service_request.title}".')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:home')


@login_required
@require_POST
def arrive_request_view(request, pk: int):
    """Mark an assigned service request as arrived via the service layer."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        arrive_request(request_id=service_request.pk, handyman=request.user)
        messages.success(request, f'Arrived at "{service_request.title}".')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:home')


@login_required
@require_POST
def complete_request_view(request, pk: int):
    """Complete an in-progress or arrived service request via the service layer."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        complete_request(request_id=service_request.pk, actor=request.user)
        messages.success(request, f'"{service_request.title}" marked as completed.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:home')


@login_required
@require_POST
def cancel_request_view(request, pk: int):
    """Cancel an open or assigned service request via the service layer."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        cancel_request(request_id=service_request.pk, actor=request.user)
        messages.success(request, f'"{service_request.title}" cancelled.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:home')


@login_required
@require_POST
def place_bid_view(request, pk: int):
    """Place a bid on an OPEN service request."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    price = request.POST.get('price', '').strip()
    message = request.POST.get('message', '').strip()

    try:
        place_bid(
            request_id=service_request.pk,
            handyman=request.user,
            price=price,
            message=message,
        )
        messages.success(request, f'Your bid of {price} has been placed.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def accept_bid_view(request, bid_id: int):
    """Accept a bid and assign the handyman to the request."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        accept_bid(bid_id=bid_id, customer=request.user)
        messages.success(
            request,
            f'Bid accepted. "{service_request.title}" is now assigned.',
        )
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def withdraw_bid_view(request, bid_id: int):
    """Withdraw a pending bid."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        withdraw_bid(bid_id=bid_id, handyman=request.user)
        messages.success(request, 'Your bid has been withdrawn.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def reject_bid_view(request, bid_id: int):
    """Reject a pending bid."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        reject_bid(bid_id=bid_id, customer=request.user)
        messages.success(request, 'Bid rejected.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def counter_offer_bid_view(request, bid_id: int):
    """Customer makes a counter-offer on a bid."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    counter_price = request.POST.get('counter_price', '').strip()
    message = request.POST.get('message', '').strip()

    try:
        counter_offer_bid(
            bid_id=bid_id,
            customer=request.user,
            counter_price=counter_price,
            message=message,
        )
        messages.success(request, f'Counter-offer of {counter_price} sent.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def accept_counter_offer_view(request, bid_id: int):
    """Handyman accepts a customer's counter-offer."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request

    try:
        updated_bid = accept_counter_offer(bid_id=bid_id, handyman=request.user)
        messages.success(
            request,
            f'Counter-offer accepted. Bid price is now {updated_bid.active_price}.',
        )
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def reject_counter_offer_view(request, bid_id: int):
    """Handyman rejects a customer's counter-offer."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request

    try:
        reject_counter_offer(bid_id=bid_id, handyman=request.user)
        messages.success(request, 'Counter-offer rejected. Bid returned to pending.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def hold_payment_view(request, pk: int):
    """Place payment for a COMPLETED request into escrow."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        hold_payment(request_id=service_request.pk, customer=request.user)
        messages.success(request, 'Payment has been placed in escrow (held).')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def release_payment_view(request, payment_id: int):
    """Release held escrow funds to SUCCESS."""
    payment = get_object_or_404(Payment, pk=payment_id)
    service_request = payment.request
    try:
        release_payment(payment_id=payment_id, customer=request.user)
        messages.success(
            request,
            f'Escrow funds released for "{service_request.title}".',
        )
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def auto_assign_request_view(request, pk: int):
    """Auto-assign the nearest available handyman to an OPEN request."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        auto_assign_request(request_id=service_request.pk)
        messages.success(
            request,
            f'Request auto-assigned to the nearest available handyman.',
        )
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


def _request_payment_amount(request_obj: ServiceRequest) -> Decimal | None:
    """Return the payable amount for a request.

    Prefer an accepted bid price, then the customer's initial budget, then the
    assigned handyman's hourly rate. Return None when no payable amount exists.
    """
    accepted_bid = (
        request_obj.bids.filter(status=Bid.Status.ACCEPTED)
        .order_by('-updated_at')
        .first()
    )
    if accepted_bid and accepted_bid.price is not None:
        amount = accepted_bid.price
    elif request_obj.initial_price is not None:
        amount = request_obj.initial_price
    elif request_obj.assigned_handyman and request_obj.assigned_handyman.hourly_rate is not None:
        amount = request_obj.assigned_handyman.hourly_rate
    else:
        return None

    try:
        amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        return None

    if amount <= 0:
        return None
    return amount.quantize(Decimal('0.01'))


@login_required
def payment_initiate(request, pk: int):
    """Initiate an eSewa checkout session for an ASSIGNED ServiceRequest."""
    request_obj = get_object_or_404(
        ServiceRequest.objects.select_related('assigned_handyman__user', 'customer'),
        pk=pk,
    )

    if request_obj.customer_id != request.user.id:
        messages.error(request, 'You are not the customer for this request.')
        return redirect('services:request_detail', pk=request_obj.pk)

    if request_obj.status != ServiceRequest.Status.ASSIGNED:
        messages.error(request, 'Payment is only available for assigned requests.')
        return redirect('services:request_detail', pk=request_obj.pk)

    amount = _request_payment_amount(request_obj)
    if amount is None:
        messages.error(request, 'No payable amount is set for this request yet.')
        return redirect('services:request_detail', pk=request_obj.pk)

    api_key = getattr(settings, "PAYMENTSNP_API_KEY", "") or os.environ.get("PAYMENTSNP_API_KEY")
    if not api_key:
        messages.error(request, 'Payment gateway is not configured.')
        return redirect('services:request_detail', pk=request_obj.pk)

    existing_success = request_obj.payments.filter(status__in=[Payment.Status.SUCCESS, Payment.Status.HELD]).first()
    if existing_success:
        messages.info(request, 'This request already has a recorded payment.')
        return redirect('services:request_detail', pk=request_obj.pk)

    payment = Payment.objects.create(
        request=request_obj,
        provider=Payment.Provider.ESEWA,
        amount=amount,
        status=Payment.Status.PENDING,
    )

    client = Paymentsnp(api_key=api_key)
    try:
        session = client.checkout.sessions.create({
            "order_id": f"REQ-{request_obj.pk}-{payment.pk}",
            "amount_minor": to_paisa(str(payment.amount)),
            "currency": "NPR",
            "customer": {
                "email": request.user.email,
                "name": request.user.get_full_name() or request.user.username,
            },
            "success_url": request.build_absolute_uri(reverse('services:payment_callback')),
            "cancel_url": request.build_absolute_uri(reverse('services:request_detail', args=[request_obj.pk])),
        }, idempotency_key=f"checkout-{payment.pk}")
    except Exception:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "updated_at"])
        messages.error(request, 'Failed to start payment checkout. Please try again.')
        return redirect('services:request_detail', pk=request_obj.pk)

    payment.session_id = session.get("id", "")
    payment.save(update_fields=["session_id", "updated_at"])

    checkout_url = session.get("checkout_url")
    if not checkout_url:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "updated_at"])
        messages.error(request, 'Failed to create checkout session.')
        return redirect('services:request_detail', pk=request_obj.pk)

    return redirect(checkout_url)


@csrf_exempt
def payment_callback(request):
    """Webhook/callback endpoint for paymentsnp eSewa events."""
    if request.method != "POST":
        return HttpResponse(status=405)

    try:
        event = Webhook.verify(
            request.body,
            request.headers.get("Paymentnp-Signature"),
            tolerance=300,
        )
    except SignatureVerificationError:
        return HttpResponse(status=400)

    event_type = event.get("type", "")

    if event_type == "payment.succeeded":
        data = event.get("data", {}) or {}
        order_id = data.get("order_id", "")
        session_data = data.get("session", {})
        session_id = session_data.get("id", "") if isinstance(session_data, dict) else ""
        transaction_id = data.get("transaction_id", "") or data.get("id", "")

        payment = None
        if order_id:
            parts = order_id.split("-")
            if len(parts) >= 3:
                try:
                    payment_pk = int(parts[-1])
                    payment = Payment.objects.filter(pk=payment_pk).first()
                except ValueError:
                    payment = None
        if payment is None and session_id:
            payment = Payment.objects.filter(session_id=session_id).first()

        if payment is not None and payment.status != Payment.Status.SUCCESS:
            payment.status = Payment.Status.SUCCESS
            if transaction_id:
                payment.transaction_id = transaction_id
            payment.save(update_fields=["status", "transaction_id"])

    return HttpResponse(status=200)
