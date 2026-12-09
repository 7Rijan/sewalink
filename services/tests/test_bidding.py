from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Bid, ServiceRequest
from services.services import accept_bid, place_bid, reject_bid, withdraw_bid


class BiddingTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman1 = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.handyman2 = User.objects.create_user(
            username='handyman2', password='Password123!', role=User.Role.HANDYMAN
        )
        self.other_customer = User.objects.create_user(
            username='customer2', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman1_profile = HandymanProfile.objects.get(user=self.handyman1)
        self.handyman2_profile = HandymanProfile.objects.get(user=self.handyman2)

    def _create_open_request(self, customer=None):
        return ServiceRequest.objects.create(
            customer=customer or self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
        )

    def test_place_bid_on_open_request(self):
        req = self._create_open_request()
        bid = place_bid(
            request_id=req.pk,
            handyman=self.handyman1,
            price='1500.00',
            message='I can fix it.',
        )
        self.assertEqual(bid.status, Bid.Status.PENDING)
        self.assertEqual(bid.handyman, self.handyman1_profile)
        self.assertEqual(str(bid.price), '1500.00')

    def test_customer_cannot_place_bid(self):
        req = self._create_open_request()
        with self.assertRaises(PermissionDenied):
            place_bid(request_id=req.pk, handyman=self.customer, price='1000.00')

    def test_bid_on_non_open_request_raises(self):
        req = self._create_open_request()
        req.status = ServiceRequest.Status.ASSIGNED
        req.assigned_handyman = self.handyman1_profile
        req.save()
        with self.assertRaises(ValidationError):
            place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')

    def test_duplicate_bid_updates_existing(self):
        req = self._create_open_request()
        bid1 = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        bid2 = place_bid(request_id=req.pk, handyman=self.handyman1, price='2000.00')
        self.assertEqual(bid1.pk, bid2.pk)
        self.assertEqual(str(bid2.price), '2000.00')
        self.assertEqual(Bid.objects.filter(request=req, handyman=self.handyman1_profile).count(), 1)

    def test_accept_bid_assigns_handyman_and_transitions(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        result = accept_bid(bid_id=bid.pk, customer=self.customer)
        req.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(req.assigned_handyman, self.handyman1_profile)
        bid.refresh_from_db()
        self.assertEqual(bid.status, Bid.Status.ACCEPTED)

    def test_accept_bid_rejects_other_pending_bids(self):
        req = self._create_open_request()
        bid1 = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        bid2 = place_bid(request_id=req.pk, handyman=self.handyman2, price='1200.00')
        accept_bid(bid_id=bid1.pk, customer=self.customer)
        bid2.refresh_from_db()
        self.assertEqual(bid2.status, Bid.Status.REJECTED)

    def test_non_customer_cannot_accept_bid(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        with self.assertRaises(PermissionDenied):
            accept_bid(bid_id=bid.pk, customer=self.other_customer)

    def test_non_bid_owner_cannot_withdraw(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        with self.assertRaises(PermissionDenied):
            withdraw_bid(bid_id=bid.pk, handyman=self.handyman2)

    def test_withdraw_bid_sets_withdrawn(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        result = withdraw_bid(bid_id=bid.pk, handyman=self.handyman1)
        self.assertEqual(result.status, Bid.Status.WITHDRAWN)

    def test_reject_bid_by_customer(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        result = reject_bid(bid_id=bid.pk, customer=self.customer)
        self.assertEqual(result.status, Bid.Status.REJECTED)

    def test_reject_bid_by_non_customer_raises(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1000.00')
        with self.assertRaises(PermissionDenied):
            reject_bid(bid_id=bid.pk, customer=self.handyman2)
