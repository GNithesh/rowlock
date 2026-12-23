import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from . import services
from .models import Booking

logger = logging.getLogger(__name__)


@shared_task
def sweep():
    result = services.sweep()
    if any(result.values()):
        logger.info("Sweep: %s", result)


@shared_task(autoretry_for=(OSError,), retry_backoff=True, max_retries=5)
def send_booking_email(kind, booking_id):
    booking = Booking.objects.select_related("user", "event").get(pk=booking_id)
    starts = timezone.localtime(booking.event.starts_at).strftime("%a %d %b, %I:%M %p")
    seats = ", ".join(item.seat.label for item in booking.items.select_related("seat"))
    if kind == "confirmed":
        subject = f"Your tickets for {booking.event.title}"
        body = f"Seats {seats}\n{starts}, {booking.event.venue}\nBooking {booking.code}"
    else:
        subject = f"A seat opened up for {booking.event.title}"
        body = (
            f"Seat {seats} is held for you for {settings.WAITLIST_OFFER_MINUTES} minutes. "
            "Open My bookings to pay for it."
        )
    send_mail(subject, body, None, [booking.user.email])


def queue_email(kind, booking_id):
    """Never let a broken queue fail a booking that is already saved."""
    try:
        send_booking_email.delay(kind, booking_id)
    except Exception:
        logger.exception("Could not queue %s email for booking %s", kind, booking_id)
