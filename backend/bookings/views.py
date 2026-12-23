from django.conf import settings
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.module_loading import import_string
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from events.models import Event

from . import payments, services
from .models import Booking, Payment, WaitlistEntry

hold_seats = import_string(settings.HOLD_SEATS_FUNCTION)


class HoldSerializer(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1)
    seat_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), min_length=1, max_length=20
    )


def booking_json(booking):
    confirmed = booking.status == Booking.Status.CONFIRMED
    event = booking.event
    return {
        "code": booking.code,
        "status": booking.status,
        "total": booking.total,
        "from_waitlist": booking.from_waitlist,
        "expires_at": booking.expires_at.isoformat(),
        "server_time": timezone.now().isoformat(),
        "event": {
            "id": event.id,
            "title": event.title,
            "city": event.city,
            "venue": event.venue,
            "starts_at": event.starts_at.isoformat(),
        },
        "seats": [
            {
                "label": item.seat.label,
                "section": item.seat.section.name,
                "section_position": item.seat.section.position,
                "price": item.price,
                "ticket_code": item.ticket_code if confirmed else None,
                "checked_in": item.checked_in_at is not None,
            }
            for item in booking.items.all()
        ],
    }


def _bookings(user):
    return (
        Booking.objects.filter(user=user)
        .select_related("event")
        .prefetch_related("items__seat__section")
    )


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def bookings(request):
    if request.method == "POST":
        data = HoldSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        booking = hold_seats(request.user, **data.validated_data)
        return Response(
            {"code": booking.code, "expires_at": booking.expires_at.isoformat()}, status=201
        )
    # Holds that were never paid for are noise in someone's history.
    mine = _bookings(request.user).exclude(status=Booking.Status.EXPIRED)
    mine = mine.exclude(status=Booking.Status.PENDING, expires_at__lte=timezone.now())
    return Response({"bookings": [booking_json(b) for b in mine[:50]]})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def booking_detail(request, code):
    return Response(booking_json(get_object_or_404(_bookings(request.user), code=code)))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def release(request, code):
    services.release_hold(request.user, code)
    return Response({"status": "released"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def cancel(request, code):
    services.cancel_booking(request.user, code)
    return Response({"status": "cancelled"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def pay(request, code):
    payment = payments.start_payment(request.user, code)
    return Response({"ref": payment.ref, "amount": payment.amount})


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def simulated_gateway(request, ref):
    """The provider's payment page. Replace this when adding a real provider."""
    payment = get_object_or_404(Payment, ref=ref, booking__user=request.user)
    if request.method == "POST":
        outcome = "succeeded" if request.data.get("outcome") == "succeeded" else "failed"
        return Response(
            {"result": payments.simulate_provider(ref, outcome), "booking": payment.booking.code}
        )
    return Response(
        {"amount": payment.amount, "status": payment.status, "booking": payment.booking.code}
    )


@api_view(["POST"])
@authentication_classes([])  # The signature is the authentication.
@permission_classes([AllowAny])
def webhook(request):
    # .body must be read before DRF parses it: the signature covers raw bytes.
    result = payments.handle_webhook(
        request._request.body, request.headers.get("X-Signature", "")
    )
    return Response({"result": result})


def _entry_json(entry):
    return {
        "id": entry.id,
        "status": entry.status,
        "section": entry.section.name,
        "section_id": entry.section_id,
        "event": {"id": entry.section.event_id, "title": entry.section.event.title},
        "offer": entry.offer.code if entry.offer else None,
        "ahead": entry.ahead,
    }


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def waitlist(request):
    if request.method == "POST":
        section_id = serializers.IntegerField(min_value=1).run_validation(
            request.data.get("section_id")
        )
        entry = services.join_waitlist(request.user, section_id)
        return Response({"id": entry.id}, status=201)
    entries = (
        WaitlistEntry.objects.filter(user=request.user, status__in=["waiting", "offered"])
        .select_related("section__event", "offer")
        .annotate(
            ahead=Count(
                "section__waitlist",
                filter=Q(
                    section__waitlist__status="waiting", section__waitlist__id__lt=F("id")
                ),
            )
        )
    )
    return Response({"entries": [_entry_json(entry) for entry in entries]})


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def waitlist_entry(request, entry_id):
    services.leave_waitlist(request.user, entry_id)
    return Response(status=204)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def check_in(request):
    if request.method == "POST":
        event_id = serializers.IntegerField(min_value=1).run_validation(
            request.data.get("event_id")
        )
        item = services.check_in(request.user, event_id, str(request.data.get("code", ""))[:40])
        return Response(
            {
                "name": item.booking.user.name,
                "seat": item.seat.label,
                "section": item.seat.section.name,
            }
        )
    events = (
        Event.objects.filter(Q(organiser=request.user) | Q(door_staff=request.user))
        .distinct()
        .order_by("starts_at")
    )
    return Response(
        {
            "events": [
                {"id": e.id, "title": e.title, "starts_at": e.starts_at.isoformat()} for e in events
            ]
        }
    )
