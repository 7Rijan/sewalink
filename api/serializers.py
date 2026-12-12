from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import serializers

from accounts.models import HandymanDocument, HandymanProfile
from services.models import Bid, Payment, Review, ServiceRequest

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = [
            'id', 'username', 'first_name', 'last_name', 'email',
            'role', 'mobile_number', 'profile_photo', 'address_text',
            'date_joined',
        ]
        read_only_fields = ['id', 'username', 'role', 'date_joined']


class UserPublicSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'name', 'role', 'profile_photo', 'address_text']
        read_only_fields = fields

    def get_name(self, obj):
        return obj.get_full_name() or obj.username


class HandymanDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = HandymanDocument
        fields = ['id', 'file', 'uploaded_at']
        read_only_fields = ['id', 'uploaded_at']


class HandymanProfileSerializer(serializers.ModelSerializer):
    user = UserPublicSerializer(read_only=True)
    skills_list = serializers.SerializerMethodField()
    review_count = serializers.SerializerMethodField()

    class Meta:
        model = HandymanProfile
        fields = [
            'id', 'user', 'skills', 'skills_list', 'hourly_rate',
            'location', 'latitude', 'longitude', 'is_available',
            'average_rating', 'review_count',
        ]
        read_only_fields = ['id', 'user', 'average_rating', 'skills_list', 'review_count']

    def get_skills_list(self, obj):
        return [s.strip() for s in (obj.skills or '').split(',') if s.strip()]

    def get_review_count(self, obj):
        return obj.reviews.count()


class HandymanProfileUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = HandymanProfile
        fields = [
            'skills', 'hourly_rate', 'location', 'latitude', 'longitude', 'is_available',
        ]

    def validate_hourly_rate(self, value):
        if value < 0:
            raise serializers.ValidationError('Hourly rate cannot be negative.')
        return value


class ServiceRequestSerializer(serializers.ModelSerializer):
    customer = UserPublicSerializer(read_only=True)
    assigned_handyman = HandymanProfileSerializer(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = ServiceRequest
        fields = [
            'id', 'customer', 'title', 'skill_type', 'description',
            'location_text', 'latitude', 'longitude', 'preferred_date_from',
            'preferred_date_to', 'status', 'status_display', 'assigned_handyman',
            'assigned_at', 'started_at', 'completed_at',
            'cancelled_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'customer', 'status', 'status_display', 'assigned_handyman',
            'assigned_at', 'started_at', 'completed_at',
            'cancelled_at', 'created_at', 'updated_at',
        ]


class ServiceRequestCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceRequest
        fields = [
            'title', 'skill_type', 'description', 'location_text',
            'latitude', 'longitude', 'preferred_date_from', 'preferred_date_to',
        ]


class BidSerializer(serializers.ModelSerializer):
    handyman = HandymanProfileSerializer(read_only=True)
    request_id = serializers.IntegerField(source='request.id', read_only=True)

    class Meta:
        model = Bid
        fields = [
            'id', 'request_id', 'handyman', 'price', 'reasoning',
            'status', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'request_id', 'handyman', 'status', 'created_at', 'updated_at',
        ]


class PlaceEstimateSerializer(serializers.Serializer):
    price = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal('0.01'))
    reasoning = serializers.CharField(required=False, allow_blank=True, max_length=500, default='')


class PaymentSerializer(serializers.ModelSerializer):
    request_id = serializers.IntegerField(source='request.id', read_only=True)

    class Meta:
        model = Payment
        fields = [
            'id', 'request_id', 'provider', 'amount', 'status',
            'session_id', 'transaction_id', 'held_at', 'released_at', 'created_at',
        ]
        read_only_fields = fields


class ReviewSerializer(serializers.ModelSerializer):
    request_id = serializers.IntegerField(source='request.id', read_only=True)
    customer = UserPublicSerializer(read_only=True)
    handyman = HandymanProfileSerializer(read_only=True)

    class Meta:
        model = Review
        fields = [
            'id', 'request_id', 'customer', 'handyman', 'rating', 'comment',
            'created_at', 'updated_at',
        ]
        read_only_fields = fields


class ReviewCreateSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        default='',
    )
