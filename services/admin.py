from django.contrib import admin

from .models import ServiceRequest


@admin.register(ServiceRequest)
class ServiceRequestAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'skill_type',
        'customer',
        'location_text',
        'latitude',
        'longitude',
        'preferred_date',
        'status',
        'assigned_handyman',
        'created_at',
    )
    list_filter = ('status', 'preferred_date', 'skill_type')
    search_fields = ('title', 'skill_type', 'description', 'location_text', 'customer__username')
