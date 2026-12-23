"""Every change to a seat goes through this file.

Locking rules
-------------
1. Seats are locked with SELECT ... FOR UPDATE, always in id order, so two
   customers picking overlapping seats can never deadlock.
2. Code that changes an existing booking locks in this order:
   booking -> payment -> seats.
3. Taking new seats locks user -> seats. It never locks another person's
   booking while holding seats; lapsed holds are expired first, in their own
   transaction.
4. Broadcasts and emails run after the commit.
"""
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User
from config.errors import DomainError
from events.consumers import broadcast_seats
from events.models import Event, Seat, Section

from .models import Booking, BookingSeat, Payment, WaitlistEntry


class SeatsTaken(DomainError):
    status = 409
    code = "seats_taken"

    def __init__(self, seats):
        labels = ", ".join(seat.label for seat in seats)
        message = (
            f"Seat {labels} was just taken. Pick another one."
            if len(seats) == 1
            else f"Seats {labels} were just taken. Pick others."
        )
        super().__init__(message, seat_ids=[seat.id for seat in seats])


# ---------------------------------------------------------------- holding


def hold_seats(user, event_id, seat_ids):
    """Hold seats for a few minutes while the customer pays."""
    seat_ids = sorted(set(seat_ids))
    now = timezone.now()

    # Cheap check with no lock. In a rush almost everyone loses, and losers
    # leave here without queueing for a row lock. The real decision is below.
    seats = list(Seat.objects.filter(event_id=event_id, id__in=seat_ids))
    if not seats or len(seats) != len(seat_ids):
        raise DomainError("Those seats are not part of this event.", status=404)
    taken = [seat for seat in seats if not seat.is_open(now)]
    if taken:
        raise SeatsTaken(taken)

    if any(seat.status == Seat.Status.HELD for seat in seats):
        lapsed = BookingSeat.objects.filter(
            seat_id__in=seat_ids, active=True, booking__status=Booking.Status.PENDING
        ).values_list("booking_id", flat=True)
        for booking_id in set(lapsed):
            expire_if_lapsed(booking_id)

    with transaction.atomic():
        # Serialises one customer's own requests so two tabs cannot both pass
        # the seat limit. Different customers do not block each other here.
        User.objects.select_for_update(no_key=True).get(pk=user.pk)
        event = Event.objects.get(pk=event_id)
        if not event.on_sale:
            raise DomainError("Booking for this event has closed.", code="closed")
        _check_customer_limits(user, event, len(seat_ids), now)

        seats = lock_seats(seat_ids)
        taken = [seat for seat in seats if seat.status != Seat.Status.AVAILABLE]
        if taken:
            raise SeatsTaken(taken)
        return create_hold(user, event, seats, minutes=settings.HOLD_MINUTES)


def lock_seats(seat_ids):
    return list(
        Seat.objects.select_for_update(of=("self",))
        .select_related("section")
        .filter(id__in=seat_ids)
        .order_by("id")
    )


def _check_customer_limits(user, event, wanted, now):
    mine = Booking.objects.filter(user=user, event=event)
    pending = mine.filter(status=Booking.Status.PENDING, expires_at__gt=now).first()
    if pending:
        raise DomainError(
            "You already have seats waiting for payment. Pay for them or release them first.",
            code="active_hold",
            status=409,
            booking=pending.code,
        )
    owned = BookingSeat.objects.filter(
        booking__in=mine.filter(status=Booking.Status.CONFIRMED), active=True
    ).count()
    if owned + wanted > settings.MAX_SEATS_PER_EVENT:
        raise DomainError(
            f"You can book up to {settings.MAX_SEATS_PER_EVENT} seats for one event"
            + (f" and you already have {owned}." if owned else "."),
            code="seat_limit",
        )


def create_hold(user, event, seats, *, minutes, from_waitlist=False):
    """The caller must already hold the locks on these seats."""
    expires_at = timezone.now() + timedelta(minutes=minutes)
    booking = Booking.objects.create(
        user=user,
        event=event,
        total=sum(seat.section.price for seat in seats),
        expires_at=expires_at,
        from_waitlist=from_waitlist,
    )
    BookingSeat.objects.bulk_create(
        BookingSeat(booking=booking, seat=seat, price=seat.section.price) for seat in seats
    )
    _set_seats(event.id, [seat.id for seat in seats], Seat.Status.HELD, expires_at)
    return booking


def _set_seats(event_id, seat_ids, status, hold_expires_at=None):
    if not seat_ids:
        return
    Seat.objects.filter(id__in=seat_ids).update(status=status, hold_expires_at=hold_expires_at)
    changes = [(seat_id, str(status)) for seat_id in seat_ids]
    transaction.on_commit(lambda: broadcast_seats(event_id, changes))


# --------------------------------------------------------------- releasing


def _release(booking, new_status):
    """Give a locked booking's seats back, to the waitlist first."""
    items = booking.items.filter(active=True)
    seats = lock_seats(list(items.values_list("seat_id", flat=True)))
    items.update(active=False)
    booking.status = new_status
    booking.save(update_fields=["status"])
    WaitlistEntry.objects.filter(offer=booking, status=WaitlistEntry.Status.OFFERED).update(
        status=WaitlistEntry.Status.CLOSED
    )
    free = [seat for seat in seats if not _offer_to_waitlist(booking.event, seat)]
    _set_seats(booking.event_id, [seat.id for seat in free], Seat.Status.AVAILABLE)


def _offer_to_waitlist(event, seat):
    """Hold a locked seat for the next person waiting. Returns True if offered."""
    if not event.on_sale:
        return False
    entry = (
        WaitlistEntry.objects.select_for_update(skip_locked=True, of=("self",))
        .select_related("user")
        .filter(section_id=seat.section_id, status=WaitlistEntry.Status.WAITING)
        .order_by("created_at", "id")
        .first()
    )
    if entry is None:
        return False
    entry.offer = create_hold(
        entry.user, event, [seat], minutes=settings.WAITLIST_OFFER_MINUTES, from_waitlist=True
    )
    entry.status = WaitlistEntry.Status.OFFERED
    entry.save(update_fields=["offer", "status"])
    _email_later("offer", entry.offer)
    return True


def _email_later(kind, booking):
    from .tasks import queue_email

    transaction.on_commit(lambda: queue_email(kind, booking.id))


@transaction.atomic
def expire_if_lapsed(booking_id):
    booking = Booking.objects.select_for_update(of=("self",)).select_related("event").get(
        pk=booking_id
    )
    if booking.status != Booking.Status.PENDING or booking.expires_at > timezone.now():
        return False
    _release(booking, Booking.Status.EXPIRED)
    return True


def _lock_own_booking(user, code):
    booking = (
        Booking.objects.select_for_update(of=("self",))
        .select_related("event")
        .filter(code=code, user=user)
        .first()
    )
    if booking is None:
        raise DomainError("Booking not found.", status=404, code="not_found")
    return booking


@transaction.atomic
def release_hold(user, code):
    """The customer decided not to pay."""
    booking = _lock_own_booking(user, code)
    if booking.status != Booking.Status.PENDING:
        raise DomainError("These seats are no longer on hold.", code="not_pending")
    _release(booking, Booking.Status.EXPIRED)
    return booking


@transaction.atomic
def cancel_booking(user, code):
    """Cancel a paid booking and refund it."""
    booking = _lock_own_booking(user, code)
    if booking.status != Booking.Status.CONFIRMED:
        raise DomainError("Only a confirmed booking can be cancelled.")
    cutoff = booking.event.starts_at - timedelta(hours=settings.CANCEL_CUTOFF_HOURS)
    if timezone.now() > cutoff:
        raise DomainError(
            f"Bookings can be cancelled until {settings.CANCEL_CUTOFF_HOURS} hours before the event."
        )
    if booking.items.filter(checked_in_at__isnull=False).exists():
        raise DomainError("A ticket from this booking has already been used.")
    # Simulated provider: with a real one, call its refund API from a task.
    Payment.objects.filter(booking=booking, status=Payment.Status.SUCCEEDED).update(
        status=Payment.Status.REFUNDED
    )
    _release(booking, Booking.Status.CANCELLED)
    return booking


def confirm_booking(booking):
    """The caller holds the booking lock and has recorded the payment."""
    items = list(booking.items.filter(active=True))
    lock_seats([item.seat_id for item in items])
    booking.status = Booking.Status.CONFIRMED
    booking.confirmed_at = timezone.now()
    booking.save(update_fields=["status", "confirmed_at"])
    WaitlistEntry.objects.filter(offer=booking).update(status=WaitlistEntry.Status.ACCEPTED)
    _set_seats(booking.event_id, [item.seat_id for item in items], Seat.Status.BOOKED)
    _email_later("confirmed", booking)


# ---------------------------------------------------------------- waitlist


def join_waitlist(user, section_id):
    section = Section.objects.select_related("event").filter(pk=section_id).first()
    if section is None or not section.event.on_sale:
        raise DomainError("This section is not on sale.", status=404)
    if section.seats.filter(status=Seat.Status.AVAILABLE).exists():
        raise DomainError("Seats are still available here, so you can book now.")
    try:
        with transaction.atomic():
            return WaitlistEntry.objects.create(user=user, section=section)
    except IntegrityError:
        raise DomainError("You are already on this waitlist.", status=409) from None


@transaction.atomic
def leave_waitlist(user, entry_id):
    updated = WaitlistEntry.objects.filter(
        pk=entry_id, user=user, status=WaitlistEntry.Status.WAITING
    ).update(status=WaitlistEntry.Status.CLOSED)
    if not updated:
        raise DomainError("You are not waiting on this list.", status=404)


def sweep():
    """Runs every few seconds: expire lapsed holds, then match any free seat
    with someone who joined a waitlist just as it became free."""
    lapsed = Booking.objects.filter(
        status=Booking.Status.PENDING, expires_at__lte=timezone.now()
    ).values_list("id", flat=True)
    expired = sum(expire_if_lapsed(booking_id) for booking_id in list(lapsed))

    offered = 0
    waiting = WaitlistEntry.objects.filter(
        status=WaitlistEntry.Status.WAITING, section__event__starts_at__gt=timezone.now()
    )
    for section_id in set(waiting.values_list("section_id", flat=True)):
        while True:
            with transaction.atomic():
                seat = (
                    Seat.objects.select_for_update(skip_locked=True, of=("self",))
                    .select_related("section", "event")
                    .filter(section_id=section_id, status=Seat.Status.AVAILABLE)
                    .order_by("id")
                    .first()
                )
                if seat is None or not _offer_to_waitlist(seat.event, seat):
                    break
                offered += 1
    return {"expired": expired, "offered": offered}


# ---------------------------------------------------------------- check-in


@transaction.atomic
def check_in(staff, event_id, ticket_code):
    event = Event.objects.filter(pk=event_id).first()
    if event is None or not (
        event.organiser_id == staff.id or event.door_staff.filter(pk=staff.pk).exists()
    ):
        raise DomainError("You are not on the door team for this event.", status=403)

    code = ticket_code.strip().upper().replace("-", "").replace(" ", "")
    booking = (
        Booking.objects.select_for_update(of=("self",))
        .filter(items__ticket_code=code, event=event)
        .first()
    )
    if booking is None:
        raise DomainError("No ticket for this event has that code.", code="unknown_ticket")
    item = booking.items.select_related("seat__section").get(ticket_code=code)
    if booking.status != Booking.Status.CONFIRMED or not item.active:
        raise DomainError("This ticket was cancelled or never paid for.", code="void_ticket")
    if item.checked_in_at:
        used = timezone.localtime(item.checked_in_at).strftime("%d %b, %I:%M %p")
        raise DomainError(f"Already used on {used}.", code="already_used", status=409)
    item.checked_in_at = timezone.now()
    item.save(update_fields=["checked_in_at"])
    return item
