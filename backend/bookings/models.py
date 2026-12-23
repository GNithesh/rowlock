import secrets

from django.conf import settings
from django.db import models

from events.models import Event, Seat, Section

# No 0/O or 1/I, because staff may have to type a code by hand.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def make_code(length=12):
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"  # seats held, waiting for payment
        CONFIRMED = "confirmed"
        EXPIRED = "expired"  # ran out of time, or the customer let go
        CANCELLED = "cancelled"  # was confirmed, then refunded

    code = models.CharField(max_length=12, unique=True, default=make_code, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings"
    )
    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name="bookings")
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    total = models.PositiveIntegerField()
    from_waitlist = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["expires_at"],
                condition=models.Q(status="pending"),
                name="booking_pending_expiry_idx",
            )
        ]

    def __str__(self):
        return self.code


class BookingSeat(models.Model):
    """One seat in one booking. Once the booking is paid, this is the ticket."""

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="items")
    seat = models.ForeignKey(Seat, on_delete=models.PROTECT, related_name="items")
    price = models.PositiveIntegerField()
    active = models.BooleanField(default=True)
    ticket_code = models.CharField(max_length=12, unique=True, default=make_code)
    checked_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["seat_id"]
        constraints = [
            # Last line of defence. Even if the locking code had a bug,
            # PostgreSQL would refuse to give one seat to two live bookings.
            models.UniqueConstraint(
                fields=["seat"], condition=models.Q(active=True), name="one_active_booking_per_seat"
            )
        ]


class Payment(models.Model):
    class Status(models.TextChoices):
        CREATED = "created"
        SUCCEEDED = "succeeded"
        FAILED = "failed"
        REFUNDED = "refunded"

    booking = models.ForeignKey(Booking, on_delete=models.PROTECT, related_name="payments")
    ref = models.CharField(max_length=24, unique=True)
    amount = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status, default=Status.CREATED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["booking"],
                condition=models.Q(status="created"),
                name="one_open_payment_per_booking",
            )
        ]


class WebhookEvent(models.Model):
    """Every payment notification we accepted. The unique id makes repeats harmless."""

    event_id = models.CharField(max_length=64, unique=True)
    payload = models.JSONField()
    received_at = models.DateTimeField(auto_now_add=True)


class WaitlistEntry(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting"
        OFFERED = "offered"
        ACCEPTED = "accepted"
        CLOSED = "closed"  # left the list, or let the offer lapse

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="waitlist"
    )
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="waitlist")
    status = models.CharField(max_length=10, choices=Status, default=Status.WAITING)
    offer = models.OneToOneField(
        Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="waitlist_entry"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "section"],
                condition=models.Q(status__in=["waiting", "offered"]),
                name="one_open_waitlist_entry",
            )
        ]
