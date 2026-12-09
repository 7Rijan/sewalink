from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import ServiceRequest
from services.services import accept_request, arrive_request, complete_request, start_request


class ServiceTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman_user = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.other_handyman_user = User.objects.create_user(
            username='handyman2', password='Password123!', role=User.Role.HANDYMAN
        )
        self.handyman_profile = HandymanProfile.objects.get(user=self.handyman_user)
        self.other_handyman_profile = HandymanProfile.objects.get(
            user=self.other_handyman_user
        )

    def _create_open_request(self, customer=None):
        return ServiceRequest.objects.create(
            customer=customer or self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
        )

    def test_accept_already_assigned_request_raises(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        # Second accept should raise ValidationError (not OPEN anymore)
        with self.assertRaises(ValidationError):
            accept_request(request_id=req.pk, handyman=self.handyman_user)

    def test_customer_cannot_accept_raises_permission_denied(self):
        req = self._create_open_request()
        with self.assertRaises(PermissionDenied):
            accept_request(request_id=req.pk, handyman=self.customer)

    def test_double_accept_second_raises(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        with self.assertRaises(ValidationError):
            accept_request(request_id=req.pk, handyman=self.handyman_user)

    def test_accept_sets_fields_and_status(self):
        req = self._create_open_request()
        result = accept_request(request_id=req.pk, handyman=self.handyman_user)
        req.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(req.assigned_handyman, self.handyman_profile)
        self.assertIsNotNone(req.assigned_at)

    def test_start_only_assigned_handyman(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        result = start_request(request_id=req.pk, handyman=self.handyman_user)
        self.assertEqual(result.status, ServiceRequest.Status.IN_PROGRESS)
        self.assertIsNotNone(result.started_at)

    def test_start_wrong_handyman_raises(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        with self.assertRaises(PermissionDenied):
            start_request(request_id=req.pk, handyman=self.other_handyman_user)

    def test_arrive_sets_fields_and_status(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        result = arrive_request(request_id=req.pk, handyman=self.handyman_user)
        req.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ARRIVED)
        self.assertIsNotNone(req.arrived_at)

    def test_arrive_only_assigned_handyman(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        with self.assertRaises(PermissionDenied):
            arrive_request(request_id=req.pk, handyman=self.other_handyman_user)

    def test_arrive_on_non_assigned_request_raises(self):
        req = self._create_open_request()
        with self.assertRaises(ValidationError):
            arrive_request(request_id=req.pk, handyman=self.handyman_user)

    def test_arrive_then_start_then_complete(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        arrive_request(request_id=req.pk, handyman=self.handyman_user)
        start_request(request_id=req.pk, handyman=self.handyman_user)
        result = complete_request(request_id=req.pk, actor=self.handyman_user)
        self.assertEqual(result.status, ServiceRequest.Status.COMPLETED)
        self.assertIsNotNone(result.started_at)
        self.assertIsNotNone(result.completed_at)

    def test_complete_only_in_progress(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        start_request(request_id=req.pk, handyman=self.handyman_user)
        result = complete_request(request_id=req.pk, actor=self.handyman_user)
        self.assertEqual(result.status, ServiceRequest.Status.COMPLETED)
        self.assertIsNotNone(result.completed_at)

    def test_complete_wrong_handyman_raises(self):
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        start_request(request_id=req.pk, handyman=self.handyman_user)
        with self.assertRaises(PermissionDenied):
            complete_request(request_id=req.pk, actor=self.other_handyman_user)

    def test_customer_can_complete_own_arrived_request(self):
        """Customer can complete their own request from ARRIVED status."""
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        arrive_request(request_id=req.pk, handyman=self.handyman_user)
        result = complete_request(request_id=req.pk, actor=self.customer)
        self.assertEqual(result.status, ServiceRequest.Status.COMPLETED)
        self.assertIsNotNone(result.completed_at)

    def test_customer_cannot_complete_other_request(self):
        """Customer cannot complete another customer's request."""
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        start_request(request_id=req.pk, handyman=self.handyman_user)
        other_customer = User.objects.create_user(
            username='other_customer', password='Password123!', role=User.Role.CUSTOMER
        )
        with self.assertRaises(PermissionDenied):
            complete_request(request_id=req.pk, actor=other_customer)

    def test_arrive_then_complete_without_start(self):
        """Handyman can complete directly from ARRIVED without starting."""
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        arrive_request(request_id=req.pk, handyman=self.handyman_user)
        result = complete_request(request_id=req.pk, actor=self.handyman_user)
        self.assertEqual(result.status, ServiceRequest.Status.COMPLETED)
        self.assertIsNotNone(result.completed_at)

    def test_complete_non_arrived_or_in_progress_raises(self):
        """Cannot complete from ASSIGNED (not arrived/in-progress)."""
        req = self._create_open_request()
        accept_request(request_id=req.pk, handyman=self.handyman_user)
        with self.assertRaises(ValidationError):
            complete_request(request_id=req.pk, actor=self.handyman_user)
