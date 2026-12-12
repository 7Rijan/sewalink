import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation

from django.conf import settings


ESEWA_URLS = {
    'sandbox': {
        'form': 'https://rc-epay.esewa.com.np/api/epay/main/v2/form',
        'status': 'https://rc-epay.esewa.com.np/api/epay/transaction/status/',
    },
    'production': {
        'form': 'https://epay.esewa.com.np/api/epay/main/v2/form',
        'status': 'https://epay.esewa.com.np/api/epay/transaction/status/',
    },
}


def get_esewa_config() -> dict[str, str]:
    """Return active eSewa ePay v2 configuration from Django settings."""
    env = getattr(settings, 'ESEWA_ENV', 'sandbox').lower()
    urls = ESEWA_URLS.get(env, ESEWA_URLS['sandbox'])
    return {
        'env': env,
        'merchant_code': getattr(settings, 'ESEWA_MERCHANT_CODE', 'EPAYTEST'),
        'secret_key': getattr(settings, 'ESEWA_SECRET_KEY', '8gBm/:&EnhH.1/q'),
        'form_url': getattr(settings, 'ESEWA_FORM_URL', urls['form']),
        'status_url': getattr(settings, 'ESEWA_STATUS_URL', urls['status']),
    }


def generate_esewa_signature(message: str, secret_key: str) -> str:
    """Compute Base64-encoded HMAC-SHA256 signature for eSewa ePay v2."""
    digest = hmac.new(
        secret_key.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode('utf-8')


def build_esewa_form_payload(
    *,
    transaction_uuid: str,
    amount: Decimal,
    success_url: str,
    failure_url: str,
) -> dict:
    """Build signed eSewa ePay v2 HTML form URL and hidden input fields."""
    config = get_esewa_config()
    total_amount = f'{Decimal(amount):.2f}'
    signed_field_names = 'total_amount,transaction_uuid,product_code'
    message = (
        f'total_amount={total_amount},'
        f'transaction_uuid={transaction_uuid},'
        f'product_code={config["merchant_code"]}'
    )
    signature = generate_esewa_signature(message, config['secret_key'])

    return {
        'form_url': config['form_url'],
        'fields': {
            'amount': total_amount,
            'tax_amount': '0',
            'total_amount': total_amount,
            'transaction_uuid': transaction_uuid,
            'product_code': config['merchant_code'],
            'product_service_charge': '0',
            'product_delivery_charge': '0',
            'success_url': success_url,
            'failure_url': failure_url,
            'signed_field_names': signed_field_names,
            'signature': signature,
        },
    }


def decode_esewa_callback_data(encoded_data: str) -> dict:
    """Decode Base64 JSON payload returned by eSewa in the `data` query param."""
    if not encoded_data:
        raise ValueError('Missing eSewa callback data.')
    padded = encoded_data + '=' * (-len(encoded_data) % 4)
    raw = base64.b64decode(padded).decode('utf-8')
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError('Invalid eSewa callback payload format.')
    return payload


def verify_esewa_callback_signature(payload: dict, secret_key: str) -> bool:
    """Verify HMAC-SHA256 signature on an eSewa callback payload."""
    signed_field_names = payload.get('signed_field_names', '')
    provided_signature = payload.get('signature', '')
    if not signed_field_names or not provided_signature:
        return False

    fields = [f.strip() for f in signed_field_names.split(',') if f.strip()]
    message = ','.join(f'{field}={payload.get(field, "")}' for field in fields)
    expected_signature = generate_esewa_signature(message, secret_key)
    return hmac.compare_digest(expected_signature, str(provided_signature))


def parse_esewa_amount(value) -> Decimal:
    """Parse eSewa amount strings (which may include commas) into Decimal."""
    try:
        cleaned = str(value).replace(',', '').strip()
        return Decimal(cleaned).quantize(Decimal('0.01'))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('Invalid amount in eSewa response.') from exc


def check_esewa_transaction_status(
    *,
    product_code: str,
    total_amount: str,
    transaction_uuid: str,
    timeout: int = 10,
) -> dict:
    """Query eSewa's transaction status API to confirm payment completion."""
    config = get_esewa_config()
    query = urllib.parse.urlencode({
        'product_code': product_code,
        'total_amount': total_amount,
        'transaction_uuid': transaction_uuid,
    })
    url = f'{config["status_url"]}?{query}'
    req = urllib.request.Request(url, method='GET')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode('utf-8')
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError('Invalid eSewa status response.')
    return data


class EsewaVerificationError(Exception):
    """Raised when an eSewa payment callback cannot be verified."""


def verify_and_complete_esewa_payment(encoded_data: str, *, expected_request_id: int | None = None):
    """Verify eSewa callback payload, confirm status, and mark Payment SUCCESS."""
    from .models import Payment

    config = get_esewa_config()
    try:
        payload = decode_esewa_callback_data(encoded_data)
    except Exception as exc:
        raise EsewaVerificationError('Invalid payment response data from eSewa.') from exc

    if not verify_esewa_callback_signature(payload, config['secret_key']):
        raise EsewaVerificationError('eSewa signature verification failed.')

    transaction_uuid = str(payload.get('transaction_uuid', '')).strip()
    if not transaction_uuid:
        raise EsewaVerificationError('Missing transaction_uuid in eSewa response.')

    payment = Payment.objects.select_related('request').filter(session_id=transaction_uuid).first()
    if payment is None:
        raise EsewaVerificationError('Matching payment record was not found.')
    if expected_request_id is not None and payment.request_id != expected_request_id:
        raise EsewaVerificationError('Payment does not belong to this service request.')

    if payment.status in (Payment.Status.SUCCESS, Payment.Status.HELD):
        return payment

    try:
        paid_amount = parse_esewa_amount(payload.get('total_amount'))
    except ValueError as exc:
        raise EsewaVerificationError('Invalid payment amount in eSewa response.') from exc

    if paid_amount != payment.amount.quantize(Decimal('0.01')):
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=['status', 'updated_at'])
        raise EsewaVerificationError('Payment amount mismatch.')

    status_value = str(payload.get('status', '')).upper()
    if status_value != 'COMPLETE':
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=['status', 'updated_at'])
        raise EsewaVerificationError(f'Payment was not completed (status: {status_value or "UNKNOWN"}).')

    if getattr(settings, 'ESEWA_VERIFY_STATUS_API', True):
        try:
            status_resp = check_esewa_transaction_status(
                product_code=str(payload.get('product_code') or config['merchant_code']),
                total_amount=f'{payment.amount:.2f}',
                transaction_uuid=transaction_uuid,
            )
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            raise EsewaVerificationError('Unable to confirm transaction status with eSewa.') from exc

        if str(status_resp.get('status', '')).upper() != 'COMPLETE':
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=['status', 'updated_at'])
            raise EsewaVerificationError('eSewa status check did not confirm completion.')

    transaction_code = str(payload.get('transaction_code') or status_resp.get('ref_id', '') if getattr(settings, 'ESEWA_VERIFY_STATUS_API', True) else payload.get('transaction_code', '')).strip()
    payment.status = Payment.Status.SUCCESS
    if transaction_code:
        payment.transaction_id = transaction_code
    payment.save(update_fields=['status', 'transaction_id', 'updated_at'])
    return payment
