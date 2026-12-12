"""Build in-app notifications from existing marketplace data."""

from django.db.models import Count, Max, Q
from django.urls import reverse

from accounts.models import HandymanProfile

from .models import Bid, Payment, Review, ServiceRequest


def _plural(count: int) -> str:
    return '' if count == 1 else 's'


def _request_url(pk: int) -> str:
    return reverse('services:request_detail', args=[pk])


def get_notifications(user):
    """Return a list of notification dicts for the given user."""
    if not getattr(user, 'is_authenticated', False):
        return []
    if user.is_handyman:
        return _handyman_notifications(user)
    return _customer_notifications(user)


def _handyman_notifications(user):
    profile = HandymanProfile.objects.filter(user=user).first()
    if profile is None:
        return []

    items = []

    open_jobs = ServiceRequest.objects.filter(status=ServiceRequest.Status.OPEN)
    skills = [skill.strip() for skill in (profile.skills or '').split(',') if skill.strip()]
    if skills:
        skill_query = Q()
        for skill in skills:
            skill_query |= Q(skill_type__iexact=skill)
        open_jobs = open_jobs.filter(skill_query)

    open_count = open_jobs.count()
    if open_count:
        items.append(
            {
                'tone': 'accent',
                'title': f'{open_count} open job{_plural(open_count)} available',
                'message': (
                    'Matching your skills and waiting for an estimate.'
                    if skills
                    else 'New requests are waiting for estimates.'
                ),
                'url': f"{reverse('services:home')}#available-jobs",
            }
        )

    assigned_jobs = (
        ServiceRequest.objects.filter(
            assigned_handyman=profile,
            status=ServiceRequest.Status.ASSIGNED,
        )
        .order_by('-assigned_at')[:3]
    )
    for job in assigned_jobs:
        items.append(
            {
                'tone': 'info',
                'title': 'Job assigned — ready to start',
                'message': job.title,
                'url': _request_url(job.pk),
            }
        )

    pending_bids = (
        Bid.objects.filter(
            handyman=profile,
            status=Bid.Status.PENDING,
            request__status=ServiceRequest.Status.OPEN,
        )
        .select_related('request')
        .order_by('-created_at')[:3]
    )
    for bid in pending_bids:
        items.append(
            {
                'tone': 'muted',
                'title': 'Estimate awaiting customer response',
                'message': f'NRs. {bid.price:.0f} on {bid.request.title}',
                'url': _request_url(bid.request_id),
            }
        )

    released_payments = (
        Payment.objects.filter(
            request__assigned_handyman=profile,
            status=Payment.Status.SUCCESS,
            released_at__isnull=False,
        )
        .select_related('request')
        .order_by('-released_at')[:2]
    )
    for payment in released_payments:
        items.append(
            {
                'tone': 'success',
                'title': f'Payment released — NRs. {payment.amount:.0f}',
                'message': payment.request.title,
                'url': _request_url(payment.request_id),
            }
        )

    recent_reviews = (
        Review.objects.filter(handyman=profile)
        .select_related('customer', 'request')
        .order_by('-created_at')[:2]
    )
    for review in recent_reviews:
        items.append(
            {
                'tone': 'success',
                'title': f'New {review.rating}-star review',
                'message': f'"{review.request.title}" by '
                f'{review.customer.get_full_name() or review.customer.username}',
                'url': _request_url(review.request_id),
            }
        )

    return items


def _customer_notifications(user):
    items = []

    estimate_rows = (
        Bid.objects.filter(
            request__customer=user,
            status=Bid.Status.PENDING,
            request__status=ServiceRequest.Status.OPEN,
        )
        .values('request_id', 'request__title')
        .annotate(total=Count('id'), latest=Max('created_at'))
        .order_by('-latest')[:3]
    )
    for row in estimate_rows:
        total = row['total']
        items.append(
            {
                'tone': 'accent',
                'title': f'{total} new estimate{_plural(total)} on "{row["request__title"]}"',
                'message': 'Review the estimates and choose a handyman.',
                'url': _request_url(row['request_id']),
            }
        )

    requests = ServiceRequest.objects.filter(customer=user)

    for job in requests.filter(status=ServiceRequest.Status.ASSIGNED).order_by('-assigned_at')[:3]:
        items.append(
            {
                'tone': 'warning',
                'title': 'Payment required',
                'message': f'Pay for "{job.title}" to let the work begin.',
                'url': _request_url(job.pk),
            }
        )

    for job in requests.filter(status=ServiceRequest.Status.IN_PROGRESS).order_by('-started_at')[:2]:
        items.append(
            {
                'tone': 'info',
                'title': 'Job in progress',
                'message': f'"{job.title}" is currently being worked on.',
                'url': _request_url(job.pk),
            }
        )

    completed_jobs = (
        requests.filter(status=ServiceRequest.Status.COMPLETED)
        .order_by('-completed_at')[:3]
    )
    for job in completed_jobs:
        payment = job.payments.order_by('-created_at').first()

        if payment is not None and payment.status == Payment.Status.HELD:
            items.append(
                {
                    'tone': 'success',
                    'title': 'Payment held in escrow',
                    'message': f'Release payment for "{job.title}" once you are satisfied.',
                    'url': _request_url(job.pk),
                }
            )
        elif payment is not None and payment.status == Payment.Status.SUCCESS:
            if payment.released_at is None:
                items.append(
                    {
                        'tone': 'info',
                        'title': 'Payment received',
                        'message': f'Hold payment for "{job.title}" in escrow until you verify the work.',
                        'url': _request_url(job.pk),
                    }
                )
            else:
                items.append(
                    {
                        'tone': 'success',
                        'title': 'Payment released',
                        'message': f'Payment for "{job.title}" has been sent to the handyman.',
                        'url': _request_url(job.pk),
                    }
                )
        else:
            items.append(
                {
                    'tone': 'warning',
                    'title': 'Job completed — payment pending',
                    'message': f'Pay for "{job.title}" to complete the escrow process.',
                    'url': _request_url(job.pk),
                }
            )

    reviewable_jobs = (
        requests.filter(
            status=ServiceRequest.Status.COMPLETED,
            review__isnull=True,
            assigned_handyman__isnull=False,
        )
        .order_by('-completed_at')[:2]
    )
    for job in reviewable_jobs:
        items.append(
            {
                'tone': 'accent',
                'title': 'Rate your handyman',
                'message': f'How did the job on "{job.title}" go? Leave a review.',
                'url': _request_url(job.pk),
            }
        )

    return items
