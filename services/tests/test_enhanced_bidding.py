from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Bid, ServiceRequest
from services.services import (
    accept_counter_offer,
    accept_bid,
    counter_offer_bid,
    expire_bids,
    place_bid,
    reject_counter_offer,
    reject_bid,
    withdraw_bid,
)


class EnhancedBiddingTests(TestCase):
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
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
        )

    def test_customer_counter_offers_bid(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        result = counter_offer_bid(
            bid_id=bid.pk, customer=self.customer, counter_price='1200.00', message='Can you do 1200?'
        )
        self.assertEqual(result.status, Bid.Status.COUNTERED)
        self.assertEqual(str(result.counter_price), '1200.00')
        self.assertEqual(result.counter_message, 'Can you do 1200?')
        self.assertTrue(result.counter_from_customer)
        self.assertEqual(result.negotiation_round, 2)

    def test_handyman_accepts_counter_offer(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        updated = accept_counter_offer(bid_id=bid.pk, handyman=self.handyman1)
        bid.refresh_from_db()
        self.assertEqual(updated.status, Bid.Status.ACCEPTED)
        self.assertEqual(str(updated.price), '1200.00')

    def test_handyman_rejects_counter_offer(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        updated = reject_counter_offer(bid_id=bid.pk, handyman=self.handyman1)
        bid.refresh_from_db()
        self.assertEqual(updated.status, Bid.Status.PENDING)
        self.assertIsNone(updated.counter_price)
        self.assertFalse(updated.counter_from_customer)

    def test_non_customer_cannot_counter_offer(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        with self.assertRaises(PermissionDenied):
            counter_offer_bid(bid_id=bid.pk, customer=self.handyman2, counter_price='1000.00')

    def test_non_bid_owner_cannot_accept_counter(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        with self.assertRaises(PermissionDenied):
            accept_counter_offer(bid_id=bid.pk, handyman=self.handyman2)

    def test_non_bid_owner_cannot_reject_counter(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        with self.assertRaises(PermissionDenied):
            reject_counter_offer(bid_id=bid.pk, handyman=self.handyman2)

    def test_counter_on_non_pending_bid_raises(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        accept_counter_offer(bid_id=bid.pk, handyman=self.handyman1)
        # Bid is now ACCEPTED, cannot counter again
        with self.assertRaises(ValidationError):
            counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1000.00')

    def test_accept_counter_on_non_countered_bid_raises(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        with self.assertRaises(ValidationError):
            accept_counter_offer(bid_id=bid.pk, handyman=self.handyman1)

    def test_accept_bid_on_countered_bid(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        result = accept_bid(bid_id=bid.pk, customer=self.customer)
        bid.refresh_from_db()
        self.assertEqual(result.status, ServiceRequest.Status.ASSIGNED)
        self.assertEqual(bid.status, Bid.Status.ACCEPTED)

    def test_accept_expired_bid_raises(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        bid.expires_at = timezone.now() - timezone.timedelta(hours=1)
        bid.save(update_fields=['expires_at'])
        with self.assertRaises(ValidationError):
            accept_bid(bid_id=bid.pk, customer=self.customer)

    def test_counter_expired_bid_raises(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        bid.expires_at = timezone.now() - timezone.timedelta(hours=1)
        bid.save(update_fields=['expires_at'])
        with self.assertRaises(ValidationError):
            counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1000.00')

    def test_expire_bids_command(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        bid.expires_at = timezone.now() - timezone.timedelta(hours=1)
        bid.save(update_fields=['expires_at'])

        count = expire_bids()
        bid.refresh_from_db()
        self.assertEqual(count, 1)
        self.assertEqual(bid.status, Bid.Status.WITHDRAWN)

    def test_multiple_negotiation_rounds(self):
        req = self._create_open_request()
        bid = place_bid(request_id=req.pk, handyman=self.handyman1, price='1500.00')
        self.assertEqual(bid.negotiation_round, 1)

        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1200.00')
        bid.refresh_from_db()
        self.assertEqual(bid.negotiation_round, 2)

        reject_counter_offer(bid_id=bid.pk, handyman=self.handyman1)
        bid.refresh_from_db()
        self.assertEqual(bid.status, Bid.Status.PENDING)
        self.assertEqual(bid.negotiation_round, 2)

        counter_offer_bid(bid_id=bid.pk, customer=self.customer, counter_price='1300.00')
        bid.refresh_from_db()
        self.assertEqual(bid.negotiation_round, 3)
        self.assertEqual(str(bid.counter_price), '1300.00')