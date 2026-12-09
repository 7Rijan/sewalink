from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.models import Bid, Payment, ServiceRequest
from services.services import hold_payment, release_payment


class EscrowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='customer1', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman_user = User.objects.create_user(
            username='handyman1', password='Password123!', role=User.Role.HANDYMAN
        )
        self.other_customer = User.objects.create_user(
            username='customer2', password='Password123!', role=User.Role.CUSTOMER
        )
        self.handyman_profile = HandymanProfile.objects.get(user=self.handyman_user)

    def _create_completed_request_with_success_payment(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            status=ServiceRequest.Status.COMPLETED,
            assigned_handyman=self.handyman_profile,
            completed_at=timezone.now(),
        )
        payment = Payment.objects.create(
            request=req,
            provider=Payment.Provider.ESEWA,
            amount=1500.00,
            status=Payment.Status.SUCCESS,
        )
        return req, payment

    def test_hold_payment_puts_in_escrow(self):
        req, payment = self._create_completed_request_with_success_payment()
        result = hold_payment(request_id=req.pk, customer=self.customer)
        self.assertEqual(result.status, Payment.Status.HELD)
        self.assertIsNotNone(result.held_at)

    def test_hold_payment_non_customer_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        with self.assertRaises(PermissionDenied):
            hold_payment(request_id=req.pk, customer=self.handyman_user)

    def test_hold_payment_on_non_completed_request_raises(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            status=ServiceRequest.Status.OPEN,
            assigned_handyman=self.handyman_profile,
        )
        with self.assertRaises(ValidationError):
            hold_payment(request_id=req.pk, customer=self.customer)

    def test_hold_payment_by_non_owner_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        with self.assertRaises(PermissionDenied):
            hold_payment(request_id=req.pk, customer=self.other_customer)

    def test_hold_already_held_payment_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        hold_payment(request_id=req.pk, customer=self.customer)
        with self.assertRaises(ValidationError):
            hold_payment(request_id=req.pk, customer=self.customer)

    def test_hold_no_successful_payment_raises(self):
        req = ServiceRequest.objects.create(
            customer=self.customer,
            title='Fix leaking pipe',
            description='Kitchen sink is dripping.',
            location_text='Jhamsikhel',
            preferred_date=timezone.now().date() + timezone.timedelta(days=1),
            status=ServiceRequest.Status.COMPLETED,
            assigned_handyman=self.handyman_profile,
            completed_at=timezone.now(),
        )
        with self.assertRaises(ValidationError):
            hold_payment(request_id=req.pk, customer=self.customer)

    def test_release_payment_releases_escrow(self):
        req, payment = self._create_completed_request_with_success_payment()
        hold_payment(request_id=req.pk, customer=self.customer)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.HELD)

        result = release_payment(payment_id=payment.pk, customer=self.customer)
        payment.refresh_from_db()
        self.assertEqual(result.status, Payment.Status.SUCCESS)
        self.assertIsNotNone(payment.released_at)

    def test_release_payment_non_customer_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        hold_payment(request_id=req.pk, customer=self.customer)
        with self.assertRaises(PermissionDenied):
            release_payment(payment_id=payment.pk, customer=self.handyman_user)

    def test_release_payment_non_owner_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        hold_payment(request_id=req.pk, customer=self.customer)
        with self.assertRaises(PermissionDenied):
            release_payment(payment_id=payment.pk, customer=self.other_customer)

    def test_release_non_held_payment_raises(self):
        req, payment = self._create_completed_request_with_success_payment()
        # Payment is SUCCESS, not HELD
        with self.assertRaises(ValidationError):
            release_payment(payment_id=payment.pk, customer=self.customer)

@override_settings(PAYMENTSNP_API_KEY='test-key')
class PaymentInitiationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username='pay_customer',
            email='pay_customer@example.com',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )
        self.other_customer = User.objects.create_user(
            username='pay_other',
            password='Password123!',
            role=User.Role.CUSTOMER,
        )
        self.handyman_user = User.objects.create_user(
            username='pay_handyman',
            password='Password123!',
            role=User.Role.HANDYMAN,
        )
        self.handyman_profile = HandymanProfile.objects.get(user=self.handyman_user)
        self.handyman_profile.hourly_rate = Decimal('500.00')
        self.handyman_profile.save(update_fields=['hourly_rate'])

    def _create_assigned_request(self, **kwargs):
        defaults = {
            'customer': self.customer,
            'title': 'Paint room',
            'description': 'Need painting.',
            'location_text': 'Kathmandu',
            'preferred_date': timezone.now().date() + timezone.timedelta(days=1),
            'status': ServiceRequest.Status.ASSIGNED,
            'assigned_handyman': self.handyman_profile,
            'initial_price': Decimal('1500.00'),
        }
        defaults.update(kwargs)
        return ServiceRequest.objects.create(**defaults)

    @patch('services.views.Paymentsnp')
    def test_payment_initiate_uses_accepted_bid_amount_and_namespaced_urls(self, mock_paymentsnp):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        Bid.objects.create(
            request=req,
            handyman=self.handyman_profile,
            price=Decimal('2200.00'),
            status=Bid.Status.ACCEPTED,
        )
        session = {'id': 'sess_123', 'checkout_url': 'https://pay.example/checkout'}
        mock_paymentsnp.return_value.checkout.sessions.create.return_value = session

        self.client.force_login(self.customer)
        response = self.client.post(reverse('services:payment_initiate', args=[req.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], 'https://pay.example/checkout')
        payment = Payment.objects.get(request=req)
        self.assertEqual(payment.amount, Decimal('2200.00'))
        self.assertEqual(payment.session_id, 'sess_123')
        _, kwargs = mock_paymentsnp.return_value.checkout.sessions.create.call_args
        payload = mock_paymentsnp.return_value.checkout.sessions.create.call_args.args[0]
        self.assertIn('/payment/callback/', payload['success_url'])
        self.assertIn(f'/requests/{req.pk}/', payload['cancel_url'])
        self.assertEqual(kwargs['idempotency_key'], f'checkout-{payment.pk}')

    @patch('services.views.Paymentsnp')
    def test_payment_initiate_falls_back_to_initial_price(self, mock_paymentsnp):
        req = self._create_assigned_request(initial_price=Decimal('1800.00'))
        mock_paymentsnp.return_value.checkout.sessions.create.return_value = {
            'id': 'sess_456',
            'checkout_url': 'https://pay.example/checkout2',
        }

        self.client.force_login(self.customer)
        response = self.client.post(reverse('services:payment_initiate', args=[req.pk]))

        self.assertEqual(response.status_code, 302)
        payment = Payment.objects.get(request=req)
        self.assertEqual(payment.amount, Decimal('1800.00'))

    def test_payment_initiate_rejects_when_no_payable_amount(self):
        req = self._create_assigned_request(initial_price=None)
        self.handyman_profile.hourly_rate = Decimal('0.00')
        self.handyman_profile.save(update_fields=['hourly_rate'])

        self.client.force_login(self.customer)
        response = self.client.post(reverse('services:payment_initiate', args=[req.pk]))

        self.assertRedirects(response, reverse('services:request_detail', args=[req.pk]))
        self.assertFalse(Payment.objects.filter(request=req).exists())
