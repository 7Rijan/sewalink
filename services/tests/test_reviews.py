from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import ServiceRequest
from reviews.services import submit_review


class ReviewTests(TestCase):
    def setUp(self):
        self.handyman_user = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.handyman_profile = HandymanProfile.objects.get(user=self.handyman_user)
        self.customer1 = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.customer2 = User.objects.create_user(
            username='customer2', password='Password123!', role=User.Role.CUSTOMER
        )

    def _create_completed_request(self, customer):
        req = ServiceRequest.objects.create(
            customer=customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            status=ServiceRequest.Status.COMPLETED,
            assigned_handyman=self.handyman_profile,
            completed_at=timezone.now(),
        )
        return req

    def test_review_before_completed_raises(self):
        req = ServiceRequest.objects.create(
            customer=self.customer1,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            status=ServiceRequest.Status.OPEN,
        )
        with self.assertRaises(ValidationError):
            submit_review(
                request_id=req.pk,
                customer=self.customer1,
                rating=5,
                comment='Great!',
            )

    def test_submit_twice_raises(self):
        req = self._create_completed_request(self.customer1)
        submit_review(
            request_id=req.pk,
            customer=self.customer1,
            rating=5,
            comment='Great!',
        )
        with self.assertRaises(ValidationError):
            submit_review(
                request_id=req.pk,
                customer=self.customer1,
                rating=4,
                comment='Again',
            )

    def test_average_rating_updates_after_two_reviews(self):
        req1 = self._create_completed_request(self.customer1)
        req2 = ServiceRequest.objects.create(
            customer=self.customer2,
            title='Fix electrical',
            description='Outlet not working.',
            location_text='Patan',
            preferred_date=timezone.now().date() + timezone.timedelta(days=2),
            status=ServiceRequest.Status.COMPLETED,
            assigned_handyman=self.handyman_profile,
            completed_at=timezone.now(),
        )

        submit_review(request_id=req1.pk, customer=self.customer1, rating=5, comment='Great!')
        submit_review(request_id=req2.pk, customer=self.customer2, rating=3, comment='OK.')

        self.handyman_profile.refresh_from_db()
        self.assertEqual(self.handyman_profile.average_rating, 4.00)

    def test_non_customer_cannot_review_raises(self):
        req = self._create_completed_request(self.customer1)
        with self.assertRaises(PermissionDenied):
            submit_review(
                request_id=req.pk,
                customer=self.handyman_user,
                rating=5,
                comment='Nope',
            )

    def test_review_transitions_to_reviewed(self):
        req = self._create_completed_request(self.customer1)
        submit_review(
            request_id=req.pk,
            customer=self.customer1,
            rating=5,
            comment='Great!',
        )
        req.refresh_from_db()
        self.assertEqual(req.status, ServiceRequest.Status.REVIEWED)
