from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Bid, ServiceRequest
from services.services import accept_estimate, place_estimate, reject_bid, withdraw_bid


class MultipleEstimatesTests(TestCase):
    """Test that multiple handymen can submit estimates and the customer selects one."""

    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.other_customer = User.objects.create_user(
            username='customer2', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman1 = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.handyman2 = User.objects.create_user(
            username='handyman2', password='Password123!', role=User.Role.HANDYMAN
        )
        self.handyman1_profile = HandymanProfile.objects.get(user=self.handyman1)
        self.handyman2_profile = HandymanProfile.objects.get(user=self.handyman2)

    def _create_open_request(self, customer=None):
        return ServiceRequest.objects.create(
            customer=customer or self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date_from=timezone.now().date() + timezone.timedelta(days=1),
        )

    def test_multiple_handymen_can_submit_estimates(self):
        """Multiple handymen can provide their estimate for the same request."""
        req = self._create_open_request()
        bid1 = place_estimate(
            request_id=req.pk, handyman=self.handyman1, price='1000.00',
            reasoning='I charge NRs. 1000 for pipe repairs.',
        )
        bid2 = place_estimate(
            request_id=req.pk, handyman=self.handyman2, price='1200.00',
            reasoning='Includes parts and labor.',
        )
        self.assertEqual(Bid.objects.filter(request=req, status=Bid.Status.PENDING).count(), 2)
        self.assertEqual(str(bid1.price), '1000.00')
        self.assertEqual(str(bid2.price), '1200.00')

    def test_customer_selects_best_estimate_and_others_are_rejected(self):
        """Customer selects the best estimate; all other pending estimates are rejected."""
        req = self._create_open_request()
        bid1 = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        bid2 = place_estimate(request_id=req.pk, handyman=self.handyman2, price='1200.00')

        result = accept_estimate(bid_id=bid2.pk, customer=self.customer)

        req.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(req.assigned_handyman, self.handyman2_profile)

        bid1.refresh_from_db()
        bid2.refresh_from_db()
        self.assertEqual(bid2.status, Bid.Status.ACCEPTED)
        self.assertEqual(bid1.status, Bid.Status.REJECTED)

    def test_customer_can_only_select_estimates_on_own_request(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        with self.assertRaises(PermissionDenied):
            accept_estimate(bid_id=bid.pk, customer=self.other_customer)

    def test_only_pending_estimates_can_be_accepted(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        accept_estimate(bid_id=bid.pk, customer=self.customer)
        # Already accepted, cannot accept again
        with self.assertRaises(ValidationError):
            accept_estimate(bid_id=bid.pk, customer=self.customer)

    def test_handyman_can_withdraw_own_estimate(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        result = withdraw_bid(bid_id=bid.pk, handyman=self.handyman1)
        self.assertEqual(result.status, Bid.Status.WITHDRAWN)

    def test_customer_can_reject_estimate(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        result = reject_bid(bid_id=bid.pk, customer=self.customer)
        self.assertEqual(result.status, Bid.Status.REJECTED)

    def test_rejected_estimate_cannot_be_accepted(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        reject_bid(bid_id=bid.pk, customer=self.customer)
        with self.assertRaises(ValidationError):
            accept_estimate(bid_id=bid.pk, customer=self.customer)

    def test_estimate_includes_reasoning(self):
        req = self._create_open_request()
        bid = place_estimate(
            request_id=req.pk, handyman=self.handyman1, price='1500.00',
            reasoning='I will replace the washer and check for leaks.',
        )
        self.assertEqual(bid.reasoning, 'I will replace the washer and check for leaks.')

    def test_estimate_without_reasoning_is_allowed(self):
        req = self._create_open_request()
        bid = place_estimate(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        self.assertEqual(bid.reasoning, '')
