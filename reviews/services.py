from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Avg

from accounts.models import HandymanProfile
from services.models import ServiceRequest
from services.state_machine import ALLOWED_TRANSITIONS

from .models import Review


@transaction.atomic
def submit_review(request_id: int, customer, rating: int, comment: str) -> Review:
    """Submit a review for a COMPLETED request. Creates Review, recalculates average_rating, transitions to REVIEWED."""
    if customer.role != 'CUSTOMER':
        raise PermissionDenied('Only customers can submit reviews.')

    request = (
        ServiceRequest.objects.select_for_update()
        .get(pk=request_id)
    )

    if request.status != ServiceRequest.Status.COMPLETED:
        raise ValidationError('Only COMPLETED requests can be reviewed.')

    if request.customer_id != customer.id:
        raise PermissionDenied('You can only review your own requests.')

    if Review.objects.filter(request=request).exists():
        raise ValidationError('A review already exists for this request.')

    review = Review.objects.create(
        request=request,
        handyman=request.assigned_handyman.user,
        customer=customer,
        rating=rating,
        comment=comment or '',
    )

    # Recalculate handyman average_rating
    profile = HandymanProfile.objects.get(user=request.assigned_handyman.user)
    avg = (
        Review.objects.filter(handyman=profile.user)
        .aggregate(avg_rating=Avg('rating'))['avg_rating']
    )
    profile.average_rating = avg
    profile.save(update_fields=['average_rating'])

    # Transition request to REVIEWED
    _transition_request(request, ServiceRequest.Status.REVIEWED, customer)

    return review


def _transition_request(request: ServiceRequest, new_status: str, actor) -> None:
    """Validate transition, set status, save."""
    current_status = request.status
    allowed_next = ALLOWED_TRANSITIONS.get(current_status, [])
    if new_status not in allowed_next:
        raise ValidationError(
            f'Cannot transition from {current_status} to {new_status}.'
        )
    request.status = new_status
    request.save()
