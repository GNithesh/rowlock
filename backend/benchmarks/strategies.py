"""Weaker versions of hold_seats, kept only to measure what each step buys.
Nothing in the app imports this file."""
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from bookings.services import SeatsTaken, _check_customer_limits, create_hold, lock_seats
from events.models import Event, Seat


def hold_naive(user, event_id, seat_ids):
    """Read, check, then write. Two readers can both see the seat as free."""
    with transaction.atomic():
        event = Event.objects.get(pk=event_id)
        _check_customer_limits(user, event, len(seat_ids), timezone.now())
        seats = list(Seat.objects.select_related("section").filter(id__in=seat_ids))
        taken = [seat for seat in seats if seat.status != Seat.Status.AVAILABLE]
        if taken:
            raise SeatsTaken(taken)
        return create_hold(user, event, seats, minutes=settings.HOLD_MINUTES)


def hold_lock_only(user, event_id, seat_ids):
    """Correct, but every loser still queues for the row lock."""
    with transaction.atomic():
        User.objects.select_for_update(no_key=True).get(pk=user.pk)
        event = Event.objects.get(pk=event_id)
        _check_customer_limits(user, event, len(seat_ids), timezone.now())
        seats = lock_seats(seat_ids)
        taken = [seat for seat in seats if seat.status != Seat.Status.AVAILABLE]
        if taken:
            raise SeatsTaken(taken)
        return create_hold(user, event, seats, minutes=settings.HOLD_MINUTES)
