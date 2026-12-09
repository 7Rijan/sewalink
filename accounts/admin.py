from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import HandymanDocument, HandymanProfile, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    fieldsets = BaseUserAdmin.fieldsets + (
        (
            'SewaLink Profile',
            {'fields': ('role', 'mobile_number', 'profile_photo', 'address_text')},
        ),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        (
            'SewaLink Profile',
            {'fields': ('role', 'mobile_number', 'profile_photo', 'address_text')},
        ),
    )
    list_display = (
        'username',
        'email',
        'first_name',
        'last_name',
        'role',
        'mobile_number',
        'is_staff',
    )
    list_filter = ('role', 'is_staff', 'is_superuser', 'is_active')
    search_fields = (
        'username',
        'email',
        'first_name',
        'last_name',
        'mobile_number',
    )


@admin.register(HandymanProfile)
class HandymanProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'skills', 'hourly_rate', 'location', 'latitude', 'longitude', 'is_available')
    list_filter = ('is_available',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'skills', 'location')


@admin.register(HandymanDocument)
class HandymanDocumentAdmin(admin.ModelAdmin):
    list_display = ('user', 'file', 'uploaded_at')
    search_fields = ('user__username', 'user__first_name', 'user__last_name')
