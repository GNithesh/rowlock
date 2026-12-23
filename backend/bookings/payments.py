"""Payments, with a simulated provider.

It follows the same pattern as Razorpay and Stripe: we open a payment, the
customer pays on the provider's page, and the provider sends a signed webhook.
Only the webhook confirms a booking, never the browser.
"""
import hashlib
import hmac
import json
import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from config.errors import DomainError

from .models import Booking, Payment, WebhookEvent
from .services import _lock_own_booking, confirm_booking


def sign(body: bytes) -> str:
    return hmac.new(settings.PAYMENT_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()


@transaction.atomic
def start_payment(user, code):
    """Open a payment, or return the one already open if the button is pressed twice."""
    booking = _lock_own_booking(user, code)
    if booking.status != Booking.Status.PENDING or booking.expires_at <= timezone.now():
        raise DomainError("Your hold ran out. Choose your seats again.", code="hold_expired")
    payment, _ = Payment.objects.get_or_create(
        booking=booking,
        status=Payment.Status.CREATED,
        defaults={"ref": f"pay_{secrets.token_hex(8)}", "amount": booking.total},
    )
    return payment


def handle_webhook(body: bytes, signature: str) -> str:
    """Apply one notification. Safe to receive any number of times, in any order."""
    if not hmac.compare_digest(sign(body), signature or ""):
        raise DomainError("Bad signature.", status=401, code="bad_signature")
    try:
        data = json.loads(body)
        event_id, kind = str(data["id"]), str(data["type"])
        ref, amount = str(data["payment_ref"]), int(data["amount"])
    except (ValueError, KeyError, TypeError):
        raise DomainError("Malformed notification.") from None

    with transaction.atomic():
        # A repeat that arrives at the same moment waits here on the unique
        # index until the first one commits, then sees it as a duplicate.
        _, is_new = WebhookEvent.objects.get_or_create(
            event_id=event_id, defaults={"payload": data}
        )
        if not is_new:
            return "duplicate"

        booking_id = Payment.objects.filter(ref=ref).values_list("booking_id", flat=True).first()
        if booking_id is None:
            raise DomainError("Unknown payment.", status=404)
        booking = Booking.objects.select_for_update().get(pk=booking_id)
        payment = Payment.objects.select_for_update().get(ref=ref)

        if payment.status != Payment.Status.CREATED:
            return "already_settled"
        if amount != payment.amount:
            raise DomainError("Amount does not match.", code="amount_mismatch")

        if kind == "payment.failed":
            payment.status = Payment.Status.FAILED
            payment.save(update_fields=["status"])
            return "failed"
        if kind != "payment.succeeded":
            return "ignored"

        if booking.status == Booking.Status.PENDING:
            # A payment a few seconds late is still fine if nobody has expired
            # the hold: we have the booking lock and the seats are still ours.
            payment.status = Payment.Status.SUCCEEDED
            payment.save(update_fields=["status"])
            confirm_booking(booking)
            return "confirmed"

        # Paid after the seats went to someone else, so give the money back.
        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=["status"])
        return "refunded"


def simulate_provider(ref, outcome):
    """Stands in for the provider's server: builds, signs and delivers a webhook."""
    payment = Payment.objects.get(ref=ref)
    body = json.dumps(
        {
            "id": f"evt_{secrets.token_hex(8)}",
            "type": f"payment.{outcome}",
            "payment_ref": ref,
            "amount": payment.amount,
        }
    ).encode()
    return handle_webhook(body, sign(body))
