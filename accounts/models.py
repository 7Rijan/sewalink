from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class User(AbstractUser):
    """Custom user model supporting Customer and Handyman roles."""

    class Role(models.TextChoices):
        CUSTOMER = 'CUSTOMER', 'Customer'
        HANDYMAN = 'HANDYMAN', 'Handyman'

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CUSTOMER,
    )
    mobile_number = models.CharField(
        max_length=15,
        unique=True,
        null=True,
        blank=True,
        help_text='Primary mobile number used to sign in.',
    )
    profile_photo = models.ImageField(
        upload_to='profile_photos/',
        null=True,
        blank=True,
    )
    address_text = models.CharField(
        max_length=255,
        blank=True,
        help_text='Primary address or service area.',
    )

    def save(self, *args, **kwargs):
        # Keep blank mobile numbers out of the unique index.
        if not self.mobile_number:
            self.mobile_number = None
        super().save(*args, **kwargs)

    @property
    def is_customer(self) -> bool:
        return self.role == self.Role.CUSTOMER

    @property
    def is_handyman(self) -> bool:
        return self.role == self.Role.HANDYMAN


class HandymanProfile(models.Model):
    """Profile containing skills, rate, and availability for a handyman."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='handyman_profile',
    )
    skills = models.CharField(
        max_length=255,
        blank=True,
        help_text='Comma-separated skills (e.g. Plumbing, Electrical, Carpentry)',
    )
    hourly_rate = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
    )
    location = models.CharField(
        max_length=255,
        blank=True,
        help_text='Service area or neighborhood (e.g. Patan, Lalitpur)',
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
    is_available = models.BooleanField(default=True)
    average_rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Average rating from customer reviews.',
    )

    def __str__(self) -> str:
        name = self.user.get_full_name() or self.user.username
        return f'{name} ({self.skills or "General Handyman"})'


class HandymanDocument(models.Model):
    """Verification document uploaded by a handyman during signup."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='handyman_documents',
    )
    file = models.FileField(upload_to='handyman_documents/')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('uploaded_at',)

    def __str__(self) -> str:
        return f'{self.user.get_full_name() or self.user.username} - {self.file.name}'
