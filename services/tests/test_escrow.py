import base64
import json
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import HandymanProfile, User
from services.esewa import generate_esewa_signature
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
            preferred_date_from=timezone.now().date() + timezone.timedelta(days=1),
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
            preferred_date_from=timezone.now().date() + timezone.timedelta(days=1),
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
            preferred_date_from=timezone.now().date() + timezone.timedelta(days=1),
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

@override_settings(
    ESEWA_ENV='sandbox',
    ESEWA_MERCHANT_CODE='EPAYTEST',
    ESEWA_SECRET_KEY='8gBm/:&EnhH.1/q',
    ESEWA_VERIFY_STATUS_API=True,
)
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
            'preferred_date_from': timezone.now().date() + timezone.timedelta(days=1),
            'status': ServiceRequest.Status.ASSIGNED,
            'assigned_handyman': self.handyman_profile,
            'initial_price': Decimal('1500.00'),
        }
        defaults.update(kwargs)
        return ServiceRequest.objects.create(**defaults)

    def _encode_esewa_callback(self, payload: dict) -> str:
        raw = json.dumps(payload).encode('utf-8')
        return base64.b64encode(raw).decode('utf-8')

    def test_payment_initiate_renders_signed_esewa_form_with_accepted_bid(self):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        Bid.objects.create(
            request=req,
            handyman=self.handyman_profile,
            price=Decimal('2200.00'),
            status=Bid.Status.ACCEPTED,
        )

        self.client.force_login(self.customer)
        response = self.client.post(reverse('services:payment_initiate', args=[req.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'services/esewa_redirect.html')
        payment = Payment.objects.get(request=req)
        self.assertEqual(payment.amount, Decimal('2200.00'))
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertTrue(payment.session_id.startswith(f'REQ-{req.pk}-{payment.pk}-'))

        form_fields = response.context['form_fields']
        self.assertEqual(response.context['form_url'], 'https://rc-epay.esewa.com.np/api/epay/main/v2/form')
        self.assertEqual(form_fields['total_amount'], '2200.00')
        self.assertEqual(form_fields['product_code'], 'EPAYTEST')
        self.assertEqual(form_fields['transaction_uuid'], payment.session_id)
        self.assertIn('/payment/callback/', form_fields['success_url'])
        self.assertIn(f'/payment/{payment.pk}/failure/', form_fields['failure_url'])

        expected_msg = f'total_amount=2200.00,transaction_uuid={payment.session_id},product_code=EPAYTEST'
        self.assertEqual(
            form_fields['signature'],
            generate_esewa_signature(expected_msg, '8gBm/:&EnhH.1/q'),
        )

    def test_payment_initiate_falls_back_to_initial_price(self):
        req = self._create_assigned_request(initial_price=Decimal('1800.00'))

        self.client.force_login(self.customer)
        response = self.client.post(reverse('services:payment_initiate', args=[req.pk]))

        self.assertEqual(response.status_code, 200)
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

    @patch('services.esewa.check_esewa_transaction_status')
    def test_payment_callback_verifies_signature_and_marks_success(self, mock_status):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        payment = Payment.objects.create(
            request=req,
            provider=Payment.Provider.ESEWA,
            amount=Decimal('1500.00'),
            status=Payment.Status.PENDING,
            session_id=f'REQ-{req.pk}-1-abc12345',
        )
        mock_status.return_value = {'status': 'COMPLETE', 'ref_id': 'ESW-REF-999'}

        payload = {
            'transaction_code': '0007XYZ',
            'status': 'COMPLETE',
            'total_amount': '1500.0',
            'transaction_uuid': payment.session_id,
            'product_code': 'EPAYTEST',
            'signed_field_names': 'transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names',
        }
        msg = ','.join(f'{k}={payload[k]}' for k in payload['signed_field_names'].split(','))
        payload['signature'] = generate_esewa_signature(msg, '8gBm/:&EnhH.1/q')

        self.client.force_login(self.customer)
        response = self.client.get(reverse('services:payment_callback'), {'data': self._encode_esewa_callback(payload)})

        self.assertRedirects(response, reverse('services:request_detail', args=[req.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESS)
        self.assertEqual(payment.transaction_id, '0007XYZ')
        mock_status.assert_called_once()

    def test_payment_callback_rejects_tampered_signature(self):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        payment = Payment.objects.create(
            request=req,
            provider=Payment.Provider.ESEWA,
            amount=Decimal('1500.00'),
            status=Payment.Status.PENDING,
            session_id=f'REQ-{req.pk}-1-tamper12',
        )
        payload = {
            'transaction_code': '0007XYZ',
            'status': 'COMPLETE',
            'total_amount': '1500.00',
            'transaction_uuid': payment.session_id,
            'product_code': 'EPAYTEST',
            'signed_field_names': 'transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names',
            'signature': 'invalid-signature',
        }

        self.client.force_login(self.customer)
        response = self.client.get(reverse('services:payment_callback'), {'data': self._encode_esewa_callback(payload)})

        self.assertRedirects(response, reverse('services:home'))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PENDING)

    def test_payment_failure_marks_pending_payment_failed(self):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        payment = Payment.objects.create(
            request=req,
            provider=Payment.Provider.ESEWA,
            amount=Decimal('1500.00'),
            status=Payment.Status.PENDING,
            session_id=f'REQ-{req.pk}-1-fail1234',
        )

        self.client.force_login(self.customer)
        response = self.client.get(reverse('services:payment_failure', args=[payment.pk]))

        self.assertRedirects(response, reverse('services:request_detail', args=[req.pk]))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)

    @patch('services.esewa.check_esewa_transaction_status')
    def test_api_payment_initiate_and_verify(self, mock_status):
        req = self._create_assigned_request(initial_price=Decimal('1500.00'))
        mock_status.return_value = {'status': 'COMPLETE', 'ref_id': 'API-REF-1'}

        self.client.force_login(self.customer)
        init_resp = self.client.post(f'/api/v1/requests/{req.pk}/payments/initiate/')
        self.assertEqual(init_resp.status_code, 201)
        data = init_resp.json()
        self.assertEqual(data['form_url'], 'https://rc-epay.esewa.com.np/api/epay/main/v2/form')
        tx_uuid = data['form_fields']['transaction_uuid']

        payload = {
            'transaction_code': 'API001',
            'status': 'COMPLETE',
            'total_amount': '1500.00',
            'transaction_uuid': tx_uuid,
            'product_code': 'EPAYTEST',
            'signed_field_names': 'transaction_code,status,total_amount,transaction_uuid,product_code,signed_field_names',
        }
        msg = ','.join(f'{k}={payload[k]}' for k in payload['signed_field_names'].split(','))
        payload['signature'] = generate_esewa_signature(msg, '8gBm/:&EnhH.1/q')

        verify_resp = self.client.post(
            f'/api/v1/requests/{req.pk}/payments/verify/',
            {'data': self._encode_esewa_callback(payload)},
            format='json',
        )
        self.assertEqual(verify_resp.status_code, 200)
        payment = Payment.objects.get(session_id=tx_uuid)
        self.assertEqual(payment.status, Payment.Status.SUCCESS)
        self.assertEqual(payment.transaction_id, 'API001')
