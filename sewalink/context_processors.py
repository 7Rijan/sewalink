"""Template context shared across SewaLink pages."""

from django.conf import settings


def support_contact(request):
    """Expose the support contact details used by the floating help widget."""
    return {
        'support_email': getattr(settings, 'SUPPORT_EMAIL', ''),
        'support_phone': getattr(settings, 'SUPPORT_PHONE', ''),
    }
