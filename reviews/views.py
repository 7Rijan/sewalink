from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect

from services.models import ServiceRequest

from .services import submit_review


@login_required
def submit_review_view(request, pk: int):
    """Handle review submission. Only calls submit_review() and redirects."""
    service_request = get_object_or_404(ServiceRequest, pk=pk)

    if request.method != 'POST':
        return redirect('services:request_detail', pk=service_request.pk)

    rating = request.POST.get('rating')
    comment = request.POST.get('comment', '')

    try:
        rating_int = int(rating)
    except (TypeError, ValueError):
        messages.error(request, 'Invalid rating.')
        return redirect('services:request_detail', pk=service_request.pk)

    try:
        submit_review(
            request_id=service_request.pk,
            customer=request.user,
            rating=rating_int,
            comment=comment,
        )
        messages.success(request, 'Thank you for your review!')
    except ValidationError as exc:
        messages.error(request, str(exc))
    except PermissionDenied as exc:
        messages.error(request, str(exc))

    return redirect('services:request_detail', pk=service_request.pk)
