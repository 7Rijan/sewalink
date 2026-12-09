from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class ServiceRequest(models.Model):
    """A handyman service request posted by a customer."""

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        ASSIGNED = 'ASSIGNED', 'Assigned'
        ARRIVED = 'ARRIVED', 'Arrived'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        COMPLETED = 'COMPLETED', 'Completed'
        REVIEWED = 'REVIEWED', 'Reviewed'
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
    preferred_date = models.DateField()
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
    arrived_at = models.DateTimeField(null=True, blank=True)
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
    """A handyman's price quote/bid on an OPEN service request."""

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        ACCEPTED = 'ACCEPTED', 'Accepted'
        REJECTED = 'REJECTED', 'Rejected'
        WITHDRAWN = 'WITHDRAWN', 'Withdrawn'
        COUNTERED = 'COUNTERED', 'Countered'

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
        help_text='Quoted price for the job.',
    )
    counter_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        help_text='Customer counter-offer price.',
    )
    message = models.TextField(
        blank=True,
        help_text='Optional message from handyman to customer.',
    )
    counter_message = models.TextField(
        blank=True,
        help_text='Customer counter-offer message.',
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    negotiation_round = models.PositiveIntegerField(
        default=1,
        help_text='Current negotiation round.',
    )
    counter_from_customer = models.BooleanField(
        default=False,
        help_text='True if the customer made the last price change.',
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When this bid expires and can no longer be accepted.',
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

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return timezone.now() > self.expires_at

    @property
    def active_price(self) -> str:
        """Return the current active price (counter_price if customer countered)."""
        if self.counter_from_customer and self.counter_price is not None:
            return self.counter_price
        return self.price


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
