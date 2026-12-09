from django.core.exceptions import ValidationError

from .models import ServiceRequest


ALLOWED_TRANSITIONS = {
    ServiceRequest.Status.OPEN: [
        ServiceRequest.Status.ASSIGNED,
        ServiceRequest.Status.CANCELLED,
    ],
    ServiceRequest.Status.ASSIGNED: [
        ServiceRequest.Status.ARRIVED,
        ServiceRequest.Status.IN_PROGRESS,
        ServiceRequest.Status.CANCELLED,
    ],
    ServiceRequest.Status.ARRIVED: [
        ServiceRequest.Status.IN_PROGRESS,
        ServiceRequest.Status.COMPLETED,
        ServiceRequest.Status.CANCELLED,
    ],
    ServiceRequest.Status.IN_PROGRESS: [
        ServiceRequest.Status.COMPLETED,
    ],
    ServiceRequest.Status.COMPLETED: [
        ServiceRequest.Status.REVIEWED,
    ],
    ServiceRequest.Status.REVIEWED: [],
    ServiceRequest.Status.CANCELLED: [],
}


def validate_transition(current_status: str, new_status: str) -> None:
    """Raise ValidationError if new_status is not an allowed next status."""
    allowed = ALLOWED_TRANSITIONS.get(current_status, [])
    if new_status not in allowed:
        raise ValidationError(
            f'Cannot transition from {current_status} to {new_status}.'
        )
