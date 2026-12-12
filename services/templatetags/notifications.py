from django import template

from services.notifications import get_notifications

register = template.Library()


@register.simple_tag(takes_context=True)
def user_notifications(context):
    """Return the current user's notifications for template rendering."""
    request = context.get('request')
    if request is None:
        return []
    return get_notifications(request.user)
