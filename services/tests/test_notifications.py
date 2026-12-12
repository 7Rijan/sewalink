from datetime import date
from decimal import Decimal

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Bid, Payment, Review, ServiceRequest
from services.notifications import get_notifications


class NotificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.profile = HandymanProfile.objects.get(user=self.handyman)
        self.profile.skills = 'Plumbing, Electrical'
        self.profile.save(update_fields=['skills'])

        self.service_request = ServiceRequest.objects.create(
            customer=self.customer,
            title='Leaky tap',
            skill_type='Plumbing',
            description='Kitchen tap is dripping.',
            location_text='Kathmandu',
            preferred_date_from=date.today(),
        )

    def test_anonymous_user_has_no_notifications(self):
        self.assertEqual(get_notifications(AnonymousUser()), [])

    def test_handyman_sees_matching_open_jobs(self):
        notifications = get_notifications(self.handyman)
        self.assertEqual(notifications[0]['title'], '1 open job available')
        self.assertTrue(notifications[0]['url'].endswith('#available-jobs'))

    def test_customer_sees_new_estimates(self):
        Bid.objects.create(
            request=self.service_request,
            handyman=self.profile,
            price=Decimal('1200.00'),
        )

        notifications = get_notifications(self.customer)
        self.assertEqual(
            notifications[0]['title'], '1 new estimate on "Leaky tap"'
        )

    def test_handyman_sees_assigned_job(self):
        self.service_request.status = ServiceRequest.Status.ASSIGNED
        self.service_request.assigned_handyman = self.profile
        self.service_request.assigned_at = timezone.now()
        self.service_request.save(update_fields=['status', 'assigned_handyman', 'assigned_at'])

        notifications = get_notifications(self.handyman)
        self.assertTrue(
            any(item['title'] == 'Job assigned — ready to start' for item in notifications)
        )

    def test_customer_sees_payment_required_for_assigned_job(self):
        self.service_request.status = ServiceRequest.Status.ASSIGNED
        self.service_request.assigned_handyman = self.profile
        self.service_request.assigned_at = timezone.now()
        self.service_request.save(update_fields=['status', 'assigned_handyman', 'assigned_at'])

        notifications = get_notifications(self.customer)
        self.assertTrue(any(item['title'] == 'Payment required' for item in notifications))

    def test_customer_sees_held_escrow_payment(self):
        self.service_request.status = ServiceRequest.Status.COMPLETED
        self.service_request.assigned_handyman = self.profile
        self.service_request.completed_at = timezone.now()
        self.service_request.save(
            update_fields=['status', 'assigned_handyman', 'completed_at']
        )
        Payment.objects.create(
            request=self.service_request,
            amount=Decimal('1200.00'),
            status=Payment.Status.HELD,
            held_at=timezone.now(),
        )

        notifications = get_notifications(self.customer)
        self.assertTrue(any(item['title'] == 'Payment held in escrow' for item in notifications))

    def test_customer_is_reminded_to_review_completed_job(self):
        self.service_request.status = ServiceRequest.Status.COMPLETED
        self.service_request.assigned_handyman = self.profile
        self.service_request.completed_at = timezone.now()
        self.service_request.save(
            update_fields=['status', 'assigned_handyman', 'completed_at']
        )

        notifications = get_notifications(self.customer)
        self.assertTrue(any(item['title'] == 'Rate your handyman' for item in notifications))

    def test_reviewed_job_no_longer_prompts_customer(self):
        self.service_request.status = ServiceRequest.Status.COMPLETED
        self.service_request.assigned_handyman = self.profile
        self.service_request.completed_at = timezone.now()
        self.service_request.save(
            update_fields=['status', 'assigned_handyman', 'completed_at']
        )
        Review.objects.create(
            request=self.service_request,
            customer=self.customer,
            handyman=self.profile,
            rating=5,
            comment='Great work.',
        )

        notifications = get_notifications(self.customer)
        self.assertFalse(any(item['title'] == 'Rate your handyman' for item in notifications))

    def test_handyman_sees_new_review_notification(self):
        self.service_request.status = ServiceRequest.Status.COMPLETED
        self.service_request.assigned_handyman = self.profile
        self.service_request.completed_at = timezone.now()
        self.service_request.save(
            update_fields=['status', 'assigned_handyman', 'completed_at']
        )
        Review.objects.create(
            request=self.service_request,
            customer=self.customer,
            handyman=self.profile,
            rating=4,
            comment='Good work.',
        )

        notifications = get_notifications(self.handyman)
        self.assertTrue(any(item['title'] == 'New 4-star review' for item in notifications))
