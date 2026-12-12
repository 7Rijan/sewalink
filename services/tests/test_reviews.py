from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Review, ServiceRequest
from services.services import submit_review


class ReviewTests(TestCase):
    def setUp(self):
        self.handyman = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.profile = HandymanProfile.objects.get(user=self.handyman)
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.other_customer = User.objects.create_user(
            username='customer2', password='Password123!', role=User.Role.CUSTOMER
        )

    def _completed_request(self, customer=None):
        return ServiceRequest.objects.create(
            customer=customer or self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date_from=date.today() + timedelta(days=1),
            status=ServiceRequest.Status.COMPLETED,
            assigned_handyman=self.profile,
            completed_at=timezone.now(),
        )

    def test_review_before_completed_raises(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date_from=date.today() + timedelta(days=1),
            status=ServiceRequest.Status.IN_PROGRESS,
            assigned_handyman=self.profile,
            started_at=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            submit_review(
                request_id=req.pk,
                customer=self.customer,
                rating=5,
                comment='Great!',
            )

    def test_customer_can_review_completed_request(self):
        req = self._completed_request()

        review = submit_review(
            request_id=req.pk,
            customer=self.customer,
            rating=5,
            comment='  Excellent work.  ',
        )

        self.assertEqual(review.rating, 5)
        self.assertEqual(review.comment, 'Excellent work.')
        self.assertEqual(review.handyman, self.profile)
        req.refresh_from_db()
        self.assertEqual(req.status, ServiceRequest.Status.COMPLETED)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.average_rating, Decimal('5.00'))

    def test_submit_twice_raises(self):
        req = self._completed_request()
        submit_review(
            request_id=req.pk,
            customer=self.customer,
            rating=5,
            comment='Great!',
        )
        with self.assertRaises(ValidationError):
            submit_review(
                request_id=req.pk,
                customer=self.customer,
                rating=4,
                comment='Again',
            )

    def test_average_rating_updates_after_two_reviews(self):
        req1 = self._completed_request(self.customer)
        req2 = self._completed_request(self.other_customer)

        submit_review(request_id=req1.pk, customer=self.customer, rating=5)
        submit_review(request_id=req2.pk, customer=self.other_customer, rating=3)

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.average_rating, Decimal('4.00'))

    def test_non_customer_cannot_review(self):
        req = self._completed_request()
        with self.assertRaises(PermissionDenied):
            submit_review(
                request_id=req.pk,
                customer=self.handyman,
                rating=5,
                comment='Nope',
            )

    def test_cannot_review_another_customers_request(self):
        req = self._completed_request()
        with self.assertRaises(PermissionDenied):
            submit_review(
                request_id=req.pk,
                customer=self.other_customer,
                rating=5,
                comment='Not mine',
            )

    def test_rating_must_be_between_one_and_five(self):
        req = self._completed_request()
        for invalid_rating in (0, 6, 'five', None):
            with self.assertRaises(ValidationError):
                submit_review(
                    request_id=req.pk,
                    customer=self.customer,
                    rating=invalid_rating,
                )

    def test_comment_length_is_limited(self):
        req = self._completed_request()
        with self.assertRaises(ValidationError):
            submit_review(
                request_id=req.pk,
                customer=self.customer,
                rating=5,
                comment='x' * 1001,
            )

    def test_review_view_creates_review(self):
        req = self._completed_request()
        self.client.force_login(self.customer)

        response = self.client.post(
            reverse('services:submit_review', args=[req.pk]),
            {'rating': '4', 'comment': 'Good service.'},
        )

        self.assertRedirects(
            response, reverse('services:request_detail', args=[req.pk])
        )
        review = Review.objects.get(request=req)
        self.assertEqual(review.rating, 4)
        self.assertEqual(review.comment, 'Good service.')

    def test_request_detail_shows_review_form_then_review(self):
        req = self._completed_request()
        self.client.force_login(self.customer)
        detail_url = reverse('services:request_detail', args=[req.pk])

        page = self.client.get(detail_url)
        self.assertContains(page, 'Rate your handyman')
        self.assertContains(page, 'name="rating"')

        submit_review(
            request_id=req.pk,
            customer=self.customer,
            rating=5,
            comment='Fantastic work.',
        )
        page = self.client.get(detail_url)
        self.assertContains(page, 'Your review')
        self.assertContains(page, 'Fantastic work.')

    def test_api_review_endpoint_creates_and_returns_review(self):
        req = self._completed_request()
        self.client.force_login(self.customer)
        url = f'/api/v1/requests/{req.pk}/review/'

        response = self.client.post(
            url,
            {'rating': 5, 'comment': 'Great job.'},
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['rating'], 5)

        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['comment'], 'Great job.')

    def test_api_review_get_is_forbidden_for_unrelated_user(self):
        req = self._completed_request()
        submit_review(
            request_id=req.pk,
            customer=self.customer,
            rating=5,
            comment='Great job.',
        )
        self.client.force_login(self.other_customer)
        response = self.client.get(f'/api/v1/requests/{req.pk}/review/')
        self.assertEqual(response.status_code, 403)

    def test_handyman_profile_shows_received_reviews(self):
        req = self._completed_request()
        submit_review(
            request_id=req.pk,
            customer=self.customer,
            rating=5,
            comment='Fantastic work.',
        )
        self.client.force_login(self.handyman)
        response = self.client.get(reverse('accounts:profile'))
        self.assertContains(response, 'Customer Reviews')
        self.assertContains(response, 'Fantastic work.')

    def test_customer_home_flags_completed_job_for_review(self):
        self._completed_request()
        self.client.force_login(self.customer)
        response = self.client.get(reverse('services:home'))
        self.assertContains(response, 'Review pending')
