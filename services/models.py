from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class ServiceRequest(models.Model):
    """A handyman service request posted by a customer."""

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        ASSIGNED = 'ASSIGNED', 'Assigned'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        COMPLETED = 'COMPLETED', 'Completed'
        CANCELLED = 'CANCELLED', 'Cancelled'

    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='service_requests',
    )
    title = models.CharField(max_length=150)
    skill_type = models.CharField(
        max_length=100,
        blank=True,
        help_text='Optional skill type (e.g. Plumbing, Electrical, Carpentry)',
    )
    description = models.TextField()
    location_text = models.CharField(
        max_length=255,
        help_text='Address, street, or neighborhood where the work is needed',
    )
    latitude = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(-90.0), MaxValueValidator(90.0)],
    )
    longitude = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(-180.0), MaxValueValidator(180.0)],
    )
    preferred_date_from = models.DateField(
        help_text='Earliest preferred date for the service.',
    )
    preferred_date_to = models.DateField(
        null=True,
        blank=True,
        help_text='Latest preferred date for the service (optional; leave blank for a single date).',
    )
    initial_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text="Customer's expected budget for the job.",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
    )
    assigned_handyman = models.ForeignKey(
        'accounts.HandymanProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_requests',
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)

    def __str__(self) -> str:
        return f'{self.title} [{self.get_status_display()}]'


class Bid(models.Model):
    """A handyman's estimate/quote on an OPEN service request.

    Handymen submit an estimated fee with optional reasoning. Customers
    review all estimates and select one to assign the request.
    """

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        ACCEPTED = 'ACCEPTED', 'Accepted'
        REJECTED = 'REJECTED', 'Rejected'
        WITHDRAWN = 'WITHDRAWN', 'Withdrawn'

    request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='bids',
    )
    handyman = models.ForeignKey(
        'accounts.HandymanProfile',
        on_delete=models.CASCADE,
        related_name='bids',
    )
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
        help_text='Estimated fee for the job.',
    )
    reasoning = models.TextField(
        blank=True,
        help_text='Optional reasoning or notes from the handyman about the estimate.',
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        constraints = [
            models.UniqueConstraint(
                fields=['request', 'handyman'],
                name='unique_bid_per_handyman_per_request',
            ),
        ]

    def __str__(self) -> str:
        return f'Bid {self.price} on Request {self.request_id} by {self.handyman_id}'


class Review(models.Model):
    """A customer's rating and review for a completed service request."""

    request = models.OneToOneField(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='review',
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reviews_given',
        limit_choices_to={'role': 'CUSTOMER'},
    )
    handyman = models.ForeignKey(
        'accounts.HandymanProfile',
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text='Rating from 1 to 5 stars.',
    )
    comment = models.TextField(
        blank=True,
        help_text='Optional written feedback about the handyman.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)

    def __str__(self) -> str:
        return f'Review {self.rating}/5 for Request {self.request_id}'


class Payment(models.Model):
    """Payment record for a ServiceRequest via eSewa (paymentsnp)."""

    class Provider(models.TextChoices):
        ESEWA = 'esewa', 'eSewa'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        HELD = 'HELD', 'Held'
        SUCCESS = 'SUCCESS', 'Success'
        FAILED = 'FAILED', 'Failed'

    request = models.ForeignKey(
        ServiceRequest,
        on_delete=models.CASCADE,
        related_name='payments',
    )
    provider = models.CharField(max_length=20, choices=Provider.choices, default=Provider.ESEWA)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    session_id = models.CharField(max_length=255, blank=True, help_text='paymentsnp checkout session ID')
    transaction_id = models.CharField(max_length=255, blank=True, help_text='Gateway transaction ID')
    held_at = models.DateTimeField(null=True, blank=True, help_text='When funds were placed in escrow.')
    released_at = models.DateTimeField(null=True, blank=True, help_text='When held funds were released.')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f'Payment {self.pk} for Request {self.request_id} — {self.status}'
