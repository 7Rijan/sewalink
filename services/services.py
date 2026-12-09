from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .geo import haversine_km
from .models import Bid, Payment, ServiceRequest
from .state_machine import ALLOWED_TRANSITIONS

BID_EXPIRY_HOURS = 24


def _get_handyman_profile(handyman) -> 'HandymanProfile':
    from accounts.models import HandymanProfile
    return HandymanProfile.objects.get(user=handyman)


def _transition(request: ServiceRequest, new_status: str, actor, allowed_roles) -> ServiceRequest:
    """Validate transition, check actor role, set timestamp, save, and return the request."""
    current_status = request.status
    allowed_next = ALLOWED_TRANSITIONS.get(current_status, [])
    if new_status not in allowed_next:
        raise ValidationError(
            f'Cannot transition from {current_status} to {new_status}.'
        )

    if actor.role not in allowed_roles:
        raise PermissionDenied(
            f'Only {"/".join(allowed_roles)} can perform this action.'
        )

    now = timezone.now()
    if new_status == ServiceRequest.Status.ASSIGNED:
        request.assigned_at = now
    elif new_status == ServiceRequest.Status.ARRIVED:
        request.arrived_at = now
    elif new_status == ServiceRequest.Status.IN_PROGRESS:
        request.started_at = now
    elif new_status == ServiceRequest.Status.COMPLETED:
        request.completed_at = now
    elif new_status == ServiceRequest.Status.CANCELLED:
        request.cancelled_at = now

    request.status = new_status
    request.save()
    return request


@transaction.atomic
def accept_request(request_id: int, handyman) -> ServiceRequest:
    """Accept an OPEN request. Sets handyman, assigned_at, transitions to ASSIGNED."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can accept service requests.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Only OPEN requests can be accepted.')

    from accounts.models import HandymanProfile

    profile = HandymanProfile.objects.get(user=handyman)
    request.assigned_handyman = profile
    return _transition(request, ServiceRequest.Status.ASSIGNED, handyman, {'HANDYMAN'})


@transaction.atomic
def start_request(request_id: int, handyman) -> ServiceRequest:
    """Start an ASSIGNED request assigned to this handyman. Sets started_at, transitions to IN_PROGRESS."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can start service requests.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status not in {
        ServiceRequest.Status.ASSIGNED,
        ServiceRequest.Status.ARRIVED,
    }:
        raise ValidationError('Only ASSIGNED or ARRIVED requests can be started.')

    if request.assigned_handyman is None or request.assigned_handyman.user_id != handyman.id:
        raise PermissionDenied('You are not the assigned handyman for this request.')

    return _transition(request, ServiceRequest.Status.IN_PROGRESS, handyman, {'HANDYMAN'})


@transaction.atomic
def arrive_request(request_id: int, handyman) -> ServiceRequest:
    """Mark an ASSIGNED request as arrived. Sets arrived_at, transitions to ARRIVED."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can mark arrival.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.ASSIGNED:
        raise ValidationError('Only ASSIGNED requests can be marked as arrived.')

    if request.assigned_handyman is None or request.assigned_handyman.user_id != handyman.id:
        raise PermissionDenied('You are not the assigned handyman for this request.')

    return _transition(request, ServiceRequest.Status.ARRIVED, handyman, {'HANDYMAN'})


@transaction.atomic
def complete_request(request_id: int, actor) -> ServiceRequest:
    """Complete an in-progress or arrived request.

    Customer can complete their own request; assigned handyman can complete.
    Allows transition from IN_PROGRESS or ARRIVED. Sets completed_at, transitions to COMPLETED.
    """
    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status not in {
        ServiceRequest.Status.IN_PROGRESS,
        ServiceRequest.Status.ARRIVED,
    }:
        raise ValidationError('Only IN_PROGRESS or ARRIVED requests can be completed.')

    if actor.role == 'CUSTOMER':
        if request.customer_id != actor.id:
            raise PermissionDenied('You can only complete your own requests.')
    elif actor.role == 'HANDYMAN':
        if (
            request.assigned_handyman is None
            or request.assigned_handyman.user_id != actor.id
        ):
            raise PermissionDenied('You are not the assigned handyman for this request.')
    else:
        raise PermissionDenied('Invalid actor role.')

    return _transition(request, ServiceRequest.Status.COMPLETED, actor, {'CUSTOMER', 'HANDYMAN'})


@transaction.atomic
def cancel_request(request_id: int, actor) -> ServiceRequest:
    """Cancel an OPEN or ASSIGNED request. Customer cancels own; handyman cancels assigned. Sets cancelled_at, transitions to CANCELLED."""
    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status not in {
        ServiceRequest.Status.OPEN,
        ServiceRequest.Status.ASSIGNED,
    }:
        raise ValidationError('Only OPEN or ASSIGNED requests can be cancelled.')

    if actor.role == 'CUSTOMER':
        if request.customer_id != actor.id:
            raise PermissionDenied('You can only cancel your own requests.')
    elif actor.role == 'HANDYMAN':
        if (
            request.assigned_handyman is None
            or request.assigned_handyman.user_id != actor.id
        ):
            raise PermissionDenied('You can only cancel requests assigned to you.')
    else:
        raise PermissionDenied('Invalid actor role.')

    return _transition(request, ServiceRequest.Status.CANCELLED, actor, {'CUSTOMER', 'HANDYMAN'})


@transaction.atomic
def place_bid(request_id: int, handyman, price: str, message: str = '') -> Bid:
    """Place a bid on an OPEN request. Only HANDYMAN can bid; one bid per handyman per request."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can place bids.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Bids can only be placed on OPEN requests.')

    profile = _get_handyman_profile(handyman)

    expires_at = timezone.now() + timezone.timedelta(hours=BID_EXPIRY_HOURS)

    bid, created = Bid.objects.update_or_create(
        request=request,
        handyman=profile,
        defaults={
            'price': price,
            'message': message or '',
            'status': Bid.Status.PENDING,
            'counter_price': None,
            'counter_message': '',
            'counter_from_customer': False,
            'negotiation_round': 1,
            'expires_at': expires_at,
        },
    )
    return bid


@transaction.atomic
def accept_bid(bid_id: int, customer) -> ServiceRequest:
    """Accept a bid. Assigns the handyman, transitions request to ASSIGNED, rejects other pending bids."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can accept bids.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    request = bid.request

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only accept bids on your own requests.')

    if bid.status not in {Bid.Status.PENDING, Bid.Status.COUNTERED}:
        raise ValidationError('Only PENDING or COUNTERED bids can be accepted.')

    if bid.is_expired:
        raise ValidationError('This bid has expired and cannot be accepted.')

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Request is no longer OPEN.')

    # Accept this bid
    bid.status = Bid.Status.ACCEPTED
    bid.save(update_fields=['status', 'updated_at'])

    # Reject all other pending/countered bids on this request
    Bid.objects.filter(
        request=request, status__in={Bid.Status.PENDING, Bid.Status.COUNTERED}
    ).exclude(pk=bid.pk).update(
        status=Bid.Status.REJECTED,
        updated_at=timezone.now(),
    )

    # Assign the request to the winning handyman
    request.assigned_handyman = bid.handyman
    return _transition(request, ServiceRequest.Status.ASSIGNED, customer, {'CUSTOMER'})


@transaction.atomic
def withdraw_bid(bid_id: int, handyman) -> Bid:
    """Withdraw a PENDING or COUNTERED bid. Only the bidding handyman can withdraw."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can withdraw bids.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    profile = _get_handyman_profile(handyman)

    if bid.handyman_id != profile.id:
        raise PermissionDenied('You can only withdraw your own bids.')

    if bid.status not in {Bid.Status.PENDING, Bid.Status.COUNTERED}:
        raise ValidationError('Only PENDING or COUNTERED bids can be withdrawn.')

    bid.status = Bid.Status.WITHDRAWN
    bid.save(update_fields=['status', 'updated_at'])
    return bid


@transaction.atomic
def reject_bid(bid_id: int, customer) -> Bid:
    """Reject a PENDING or COUNTERED bid. Only the request's customer can reject."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can reject bids.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    if bid.request.customer_id != customer.id:
        raise PermissionDenied('You can only reject bids on your own requests.')

    if bid.status not in {Bid.Status.PENDING, Bid.Status.COUNTERED}:
        raise ValidationError('Only PENDING or COUNTERED bids can be rejected.')

    bid.status = Bid.Status.REJECTED
    bid.save(update_fields=['status', 'updated_at'])
    return bid


@transaction.atomic
def counter_offer_bid(bid_id: int, customer, counter_price: str, message: str = '') -> Bid:
    """Customer makes a counter-offer on a PENDING or COUNTERED bid.

    Sets counter_price, counter_message, transitions to COUNTERED,
    increments negotiation_round, and extends expiry.
    """
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can make counter-offers.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    request = bid.request

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only counter offers on your own requests.')

    if bid.status not in {Bid.Status.PENDING, Bid.Status.COUNTERED}:
        raise ValidationError('Only PENDING or COUNTERED bids can be countered.')

    if bid.is_expired:
        raise ValidationError('This bid has expired and cannot be countered.')

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Request is no longer OPEN.')

    bid.counter_price = counter_price
    bid.counter_message = message or ''
    bid.counter_from_customer = True
    bid.status = Bid.Status.COUNTERED
    bid.negotiation_round += 1
    bid.expires_at = timezone.now() + timezone.timedelta(hours=BID_EXPIRY_HOURS)
    bid.save(update_fields=[
        'counter_price', 'counter_message', 'counter_from_customer',
        'status', 'negotiation_round', 'expires_at', 'updated_at',
    ])
    return bid


@transaction.atomic
def accept_counter_offer(bid_id: int, handyman) -> Bid:
    """Handyman accepts the customer's counter-offer.

    Sets bid price to counter_price, transitions to ACCEPTED.
    """
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can accept counter-offers.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    profile = _get_handyman_profile(handyman)

    if bid.handyman_id != profile.id:
        raise PermissionDenied('You can only accept counter-offers on your own bids.')

    if bid.status != Bid.Status.COUNTERED:
        raise ValidationError('Only COUNTERED bids can be accepted.')

    if bid.is_expired:
        raise ValidationError('This counter-offer has expired.')

    if bid.counter_price is None:
        raise ValidationError('No counter-offer price to accept.')

    # Accept the counter-offer: adopt customer's price
    bid.price = bid.counter_price
    bid.counter_from_customer = False
    bid.counter_price = None
    bid.counter_message = ''
    bid.status = Bid.Status.ACCEPTED
    bid.expires_at = None
    bid.save(update_fields=[
        'price', 'counter_from_customer', 'counter_price', 'counter_message',
        'status', 'expires_at', 'updated_at',
    ])
    return bid


@transaction.atomic
def reject_counter_offer(bid_id: int, handyman) -> Bid:
    """Handyman rejects the customer's counter-offer.

    Clears the counter-offer, returns bid to PENDING with original price.
    """
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can reject counter-offers.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    profile = _get_handyman_profile(handyman)

    if bid.handyman_id != profile.id:
        raise PermissionDenied('You can only reject counter-offers on your own bids.')

    if bid.status != Bid.Status.COUNTERED:
        raise ValidationError('Only COUNTERED bids can be rejected.')

    # Clear counter-offer, return to PENDING
    bid.counter_price = None
    bid.counter_message = ''
    bid.counter_from_customer = False
    bid.status = Bid.Status.PENDING
    bid.expires_at = timezone.now() + timezone.timedelta(hours=BID_EXPIRY_HOURS)
    bid.save(update_fields=[
        'counter_price', 'counter_message', 'counter_from_customer',
        'status', 'expires_at', 'updated_at',
    ])
    return bid


@transaction.atomic
def expire_bids() -> int:
    """Mark all expired PENDING/COUNTERED bids as WITHDRAWN. Returns count of expired bids."""
    now = timezone.now()
    expired = Bid.objects.filter(
        status__in={Bid.Status.PENDING, Bid.Status.COUNTERED},
        expires_at__lt=now,
    )
    count = expired.count()
    expired.update(status=Bid.Status.WITHDRAWN, updated_at=now)
    return count


@transaction.atomic
def hold_payment(request_id: int, customer) -> Payment:
    """Place payment for a COMPLETED request into escrow (HELD). Only the customer can hold."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can hold payment in escrow.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.COMPLETED:
        raise ValidationError('Payment can only be held for COMPLETED requests.')

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only hold payment for your own requests.')

    payment = (
        Payment.objects.select_for_update()
        .filter(request=request, status=Payment.Status.SUCCESS)
        .first()
    )

    if payment is None:
        raise ValidationError('No successful payment found to hold for this request.')

    if payment.status == Payment.Status.HELD:
        raise ValidationError('Payment is already held in escrow.')

    payment.status = Payment.Status.HELD
    payment.held_at = timezone.now()
    payment.save(update_fields=['status', 'held_at', 'updated_at'])
    return payment


@transaction.atomic
def release_payment(payment_id: int, customer) -> Payment:
    """Release held escrow funds to SUCCESS. Only the customer can release."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can release held payment.')

    payment = (
        Payment.objects.select_for_update()
        .get(pk=payment_id)
    )

    request = payment.request

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only release payment for your own requests.')

    if payment.status != Payment.Status.HELD:
        raise ValidationError('Only HELD payments can be released.')

    payment.status = Payment.Status.SUCCESS
    payment.released_at = timezone.now()
    payment.save(update_fields=['status', 'released_at', 'updated_at'])
    return payment


@transaction.atomic
def auto_assign_request(request_id: int) -> ServiceRequest:
    """Auto-assign the nearest available handyman to an OPEN request.

    Finds handymen who are available, have coordinates, and whose skills
    match the request's skill_type. Picks the one with the smallest
    haversine distance to the request location. Sets assigned_handyman,
    assigned_at, and transitions to ASSIGNED.
    """
    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Only OPEN requests can be auto-assigned.')

    if request.latitude is None or request.longitude is None:
        raise ValidationError('Request must have coordinates for auto-assignment.')

    from accounts.models import HandymanProfile

    handymen = HandymanProfile.objects.filter(
        is_available=True,
        latitude__isnull=False,
        longitude__isnull=False,
    )

    skill_type = (request.skill_type or '').strip().lower()
    candidates = []

    for handyman in handymen:
        handyman_skills = [s.strip().lower() for s in (handyman.skills or '').split(',') if s.strip()]
        if skill_type and skill_type not in handyman_skills:
            continue

        distance = haversine_km(
            request.latitude,
            request.longitude,
            handyman.latitude,
            handyman.longitude,
        )
        candidates.append((distance, handyman))

    if not candidates:
        raise ValidationError('No available handymen match this request.')

    candidates.sort(key=lambda item: item[0])
    nearest_handyman = candidates[0][1]

    request.assigned_handyman = nearest_handyman
    return _transition(request, ServiceRequest.Status.ASSIGNED, nearest_handyman.user, {'HANDYMAN'})
