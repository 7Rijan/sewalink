from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import HandymanProfile, User


@receiver(post_save, sender=User)
def ensure_handyman_profile(sender, instance: User, **kwargs) -> None:
    """Create a HandymanProfile automatically when a handyman user is saved."""
    if instance.is_handyman:
        HandymanProfile.objects.get_or_create(user=instance)
