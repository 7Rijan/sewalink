from django.contrib import admin

from .models import Review, ServiceRequest


@admin.register(ServiceRequest)
class ServiceRequestAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'skill_type',
        'customer',
        'location_text',
        'latitude',
        'longitude',
        'preferred_date_from',
        'preferred_date_to',
        'status',
        'assigned_handyman',
        'created_at',
    )
    list_filter = ('status', 'preferred_date_from', 'skill_type')
    search_fields = ('title', 'skill_type', 'description', 'location_text', 'customer__username')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('request', 'customer', 'handyman', 'rating', 'created_at')
    list_filter = ('rating', 'created_at')
    search_fields = (
        'request__title',
        'customer__username',
        'handyman__user__username',
        'comment',
    )
    readonly_fields = ('created_at', 'updated_at')
