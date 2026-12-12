from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Avg
from django.utils import timezone

from .models import Bid, Payment, Review, ServiceRequest
from .state_machine import ALLOWED_TRANSITIONS

MAX_MONEY_AMOUNT = Decimal('99999999.99')
MAX_BID_REASONING_LENGTH = 500
MAX_REVIEW_COMMENT_LENGTH = 1000


def _clean_money(raw, label: str) -> Decimal:
    """Parse and validate a monetary input from a form or API payload."""
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError(f'Enter a valid {label}.')

    if not value.is_finite():
        raise ValidationError(f'Enter a valid {label}.')
    if value <= 0:
        raise ValidationError(f'The {label} must be greater than zero.')
    if value > MAX_MONEY_AMOUNT:
        raise ValidationError(f'The {label} is too large.')

    if value.as_tuple().exponent < -2:
        value = value.quantize(Decimal('0.01'))
    return value


def _clean_reasoning(raw, label: str = 'reasoning') -> str:
    """Normalize and length-limit an optional handyman reasoning note."""
    reasoning = (raw or '').strip()
    if len(reasoning) > MAX_BID_REASONING_LENGTH:
        raise ValidationError(
            f'The {label} must be {MAX_BID_REASONING_LENGTH} characters or fewer.'
        )
    return reasoning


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

    if request.status != ServiceRequest.Status.ASSIGNED:
        raise ValidationError('Only ASSIGNED requests can be started.')

    if request.assigned_handyman is None or request.assigned_handyman.user_id != handyman.id:
        raise PermissionDenied('You are not the assigned handyman for this request.')

    return _transition(request, ServiceRequest.Status.IN_PROGRESS, handyman, {'HANDYMAN'})



@transaction.atomic
def complete_request(request_id: int, actor) -> ServiceRequest:
    """Complete an IN_PROGRESS request.

    Customer can complete their own request; assigned handyman can complete.
    Sets completed_at, transitions to COMPLETED.
    """
    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.IN_PROGRESS:
        raise ValidationError('Only IN_PROGRESS requests can be completed.')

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
def place_estimate(request_id: int, handyman, price: str, reasoning: str = '') -> Bid:
    """Place an estimate on an OPEN request. Only HANDYMAN can estimate; one estimate per handyman per request."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can place estimates.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Estimates can only be placed on OPEN requests.')

    profile = _get_handyman_profile(handyman)

    price = _clean_money(price, 'estimate price')
    reasoning = _clean_reasoning(reasoning)

    bid, created = Bid.objects.update_or_create(
        request=request,
        handyman=profile,
        defaults={
            'price': price,
            'reasoning': reasoning or '',
            'status': Bid.Status.PENDING,
        },
    )
    return bid


@transaction.atomic
def accept_estimate(bid_id: int, customer) -> ServiceRequest:
    """Accept an estimate. Assigns the handyman, transitions request to ASSIGNED, rejects other pending estimates."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can accept estimates.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    request = bid.request

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only accept estimates on your own requests.')

    if bid.status != Bid.Status.PENDING:
        raise ValidationError('Only PENDING estimates can be accepted.')

    if request.status != ServiceRequest.Status.OPEN:
        raise ValidationError('Request is no longer OPEN.')

    # Accept this estimate
    bid.status = Bid.Status.ACCEPTED
    bid.save(update_fields=['status', 'updated_at'])

    # Reject all other pending bids on this request
    Bid.objects.filter(
        request=request, status=Bid.Status.PENDING
    ).exclude(pk=bid.pk).update(
        status=Bid.Status.REJECTED,
        updated_at=timezone.now(),
    )

    # Assign the request to the winning handyman
    request.assigned_handyman = bid.handyman
    return _transition(request, ServiceRequest.Status.ASSIGNED, customer, {'CUSTOMER'})


@transaction.atomic
def withdraw_bid(bid_id: int, handyman) -> Bid:
    """Withdraw a PENDING estimate. Only the bidding handyman can withdraw."""
    if handyman.role != 'HANDYMAN':
        raise PermissionDenied('Only handyman accounts can withdraw estimates.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    profile = _get_handyman_profile(handyman)

    if bid.handyman_id != profile.id:
        raise PermissionDenied('You can only withdraw your own estimates.')

    if bid.status != Bid.Status.PENDING:
        raise ValidationError('Only PENDING estimates can be withdrawn.')

    bid.status = Bid.Status.WITHDRAWN
    bid.save(update_fields=['status', 'updated_at'])
    return bid


@transaction.atomic
def reject_bid(bid_id: int, customer) -> Bid:
    """Reject a PENDING estimate. Only the request's customer can reject."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can reject estimates.')

    bid = (
        Bid.objects.select_for_update()
        .get(pk=bid_id)
    )

    if bid.request.customer_id != customer.id:
        raise PermissionDenied('You can only reject estimates on your own requests.')

    if bid.status != Bid.Status.PENDING:
        raise ValidationError('Only PENDING estimates can be rejected.')

    bid.status = Bid.Status.REJECTED
    bid.save(update_fields=['status', 'updated_at'])
    return bid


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
def submit_review(request_id: int, customer, rating, comment: str = '') -> Review:
    """Create a review for a COMPLETED request and refresh the handyman's rating."""
    if getattr(customer, 'role', None) != 'CUSTOMER':
        raise PermissionDenied('Only customers can review handymen.')

    service_request = (
        ServiceRequest.objects.select_for_update()
        .select_related('assigned_handyman')
        .get(pk=request_id)
    )

    if service_request.customer_id != customer.id:
        raise PermissionDenied('You can only review your own service requests.')

    if service_request.status != ServiceRequest.Status.COMPLETED:
        raise ValidationError(
            'You can review a handyman only after the job is completed.'
        )

    handyman = service_request.assigned_handyman
    if handyman is None:
        raise ValidationError('This request does not have an assigned handyman.')

    if Review.objects.filter(request=service_request).exists():
        raise ValidationError('You have already reviewed this job.')

    try:
        rating_value = int(rating)
    except (TypeError, ValueError):
        raise ValidationError('Choose a rating between 1 and 5 stars.')

    if rating_value < 1 or rating_value > 5:
        raise ValidationError('Choose a rating between 1 and 5 stars.')

    cleaned_comment = (comment or '').strip()
    if len(cleaned_comment) > MAX_REVIEW_COMMENT_LENGTH:
        raise ValidationError(
            f'Reviews must be {MAX_REVIEW_COMMENT_LENGTH} characters or fewer.'
        )

    review = Review.objects.create(
        request=service_request,
        customer=customer,
        handyman=handyman,
        rating=rating_value,
        comment=cleaned_comment,
    )

    average = Review.objects.filter(handyman=handyman).aggregate(value=Avg('rating'))['value']
    handyman.average_rating = (
        Decimal(str(average)).quantize(Decimal('0.01')) if average is not None else None
    )
    handyman.save(update_fields=['average_rating'])

    return review

