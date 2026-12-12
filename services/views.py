import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.models import HandymanProfile

from .esewa import (
    EsewaVerificationError,
    build_esewa_form_payload,
    verify_and_complete_esewa_payment,
)

from .forms import ServiceRequestForm
from .geo import haversine_km
from .models import Bid, Payment, Review, ServiceRequest
from .services import (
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
            {'name': 'Tap & Mixer Repair', 'category': 'Plumbing', 'price': 'From NRs. 350', 'meta': 'Leakage / fitting'},
            {'name': 'Electrical Inspection', 'category': 'Electrical', 'price': 'From NRs. 500', 'meta': 'Safety check'},
            {'name': 'Furniture Repair', 'category': 'Carpentry', 'price': 'Custom quote', 'meta': 'Doors / cabinets'},
            {'name': 'Computer Repair', 'category': 'Computer Repair', 'price': 'From NRs. 300', 'meta': 'Laptop / desktop'},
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

            my_jobs = list(
                ServiceRequest.objects.filter(assigned_handyman=profile)
                .select_related('customer')
            )
            active_statuses = {
                ServiceRequest.Status.ASSIGNED,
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
                    'skill_filter': skill_filter,
                    'skill_suggestions': _build_skill_suggestions(profile),
                    'open_requests': open_requests,
                    'my_jobs': my_jobs,
                    'accepted_jobs': accepted_jobs,
                    'active_jobs_count': len(accepted_jobs),
                }
            )
        else:
            my_requests = list(
                ServiceRequest.objects.filter(customer=request.user)
                .select_related('assigned_handyman__user', 'review')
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


@login_required
def request_detail_view(request, pk: int):
    """Show full details and a Leaflet map for a single ServiceRequest."""
    service_request = get_object_or_404(
        ServiceRequest.objects.select_related('customer', 'assigned_handyman__user'),
        pk=pk,
    )

    is_owner = service_request.customer_id == request.user.id
    if request.user.is_authenticated and request.user.is_handyman:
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

    payment = (
        service_request.payments.filter(
            status__in=[Payment.Status.HELD, Payment.Status.SUCCESS]
        )
        .order_by('-created_at')
        .first()
    )

    has_successful_payment = payment is not None
    review = Review.objects.filter(request=service_request).first()

    return render(
        request,
        'services/request_detail.html',
        {
            'service_request': service_request,
            'distance_km': distance_km,
            'request_coords': request_coords,
            'has_successful_payment': has_successful_payment,
            'payment': payment,
            'review': review,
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
def place_estimate_view(request, pk: int):
    """Place an estimate on an OPEN service request."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    price = request.POST.get('price', '').strip()
    reasoning = request.POST.get('reasoning', '').strip()

    try:
        bid = place_estimate(
            request_id=service_request.pk,
            handyman=request.user,
            price=price,
            reasoning=reasoning,
        )
        messages.success(request, f'Your estimate of NRs. {bid.price} has been submitted.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def accept_estimate_view(request, bid_id: int):
    """Accept an estimate and assign the handyman to the request."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        sr = accept_estimate(bid_id=bid_id, customer=request.user)
        messages.success(
            request,
            f'Estimate accepted. "{service_request.title}" is now assigned.',
        )
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def withdraw_bid_view(request, bid_id: int):
    """Withdraw a pending estimate."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        withdraw_bid(bid_id=bid_id, handyman=request.user)
        messages.success(request, 'Your estimate has been withdrawn.')
    except ValidationError as exc:
        messages.warning(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))
    return redirect('services:request_detail', pk=service_request.pk)


@login_required
@require_POST
def reject_bid_view(request, bid_id: int):
    """Reject a pending estimate."""
    bid = get_object_or_404(Bid, pk=bid_id)
    service_request = bid.request
    try:
        reject_bid(bid_id=bid_id, customer=request.user)
        messages.success(request, 'Estimate rejected.')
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
def submit_review_view(request, pk: int):
    """Submit a customer review for a completed service request."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)
    try:
        submit_review(
            request_id=service_request.pk,
            customer=request.user,
            rating=request.POST.get('rating'),
            comment=request.POST.get('comment', ''),
        )
        messages.success(request, 'Thank you for reviewing your handyman!')
    except ValidationError as exc:
        messages.error(request, str(exc))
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
@require_POST
def payment_initiate(request, pk: int):
    """Initiate a direct eSewa ePay v2 checkout for an ASSIGNED or COMPLETED request."""
    request_obj = get_object_or_404(
        ServiceRequest.objects.select_related('assigned_handyman__user', 'customer'),
        pk=pk,
    )

    if request_obj.customer_id != request.user.id:
        messages.error(request, 'You are not the customer for this request.')
        return redirect('services:request_detail', pk=request_obj.pk)

    if request_obj.status not in (ServiceRequest.Status.ASSIGNED, ServiceRequest.Status.COMPLETED):
        messages.error(request, 'Payment is only available for assigned or completed requests.')
        return redirect('services:request_detail', pk=request_obj.pk)

    amount = _request_payment_amount(request_obj)
    if amount is None:
        messages.error(request, 'No payable amount is set for this request yet.')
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
    transaction_uuid = f'REQ-{request_obj.pk}-{payment.pk}-{uuid.uuid4().hex[:8]}'
    payment.session_id = transaction_uuid
    payment.save(update_fields=['session_id', 'updated_at'])

    success_url = request.build_absolute_uri(reverse('services:payment_callback'))
    failure_url = request.build_absolute_uri(reverse('services:payment_failure', args=[payment.pk]))
    payload = build_esewa_form_payload(
        transaction_uuid=transaction_uuid,
        amount=payment.amount,
        success_url=success_url,
        failure_url=failure_url,
    )

    return render(request, 'services/esewa_redirect.html', {
        'payment': payment,
        'service_request': request_obj,
        'form_url': payload['form_url'],
        'form_fields': payload['fields'],
    })


@require_GET
def payment_callback(request):
    """Handle eSewa ePay v2 success redirect and verify the transaction."""
    encoded_data = request.GET.get('data', '')
    try:
        payment = verify_and_complete_esewa_payment(encoded_data)
    except EsewaVerificationError as exc:
        messages.error(request, str(exc))
        return redirect('services:home')

    messages.success(request, f'eSewa payment of NRs. {payment.amount} verified successfully.')
    return redirect('services:request_detail', pk=payment.request_id)


@login_required
@require_GET
def payment_failure(request, payment_id: int):
    """Handle eSewa ePay v2 failure or cancellation redirect."""
    payment = get_object_or_404(Payment.objects.select_related('request'), pk=payment_id)
    if payment.request.customer_id == request.user.id and payment.status == Payment.Status.PENDING:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=['status', 'updated_at'])
    messages.error(request, 'eSewa payment was cancelled or failed. You can try again.')
    return redirect('services:request_detail', pk=payment.request_id)
