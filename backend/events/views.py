import hashlib
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.models import User
from bookings.models import Booking, BookingSeat, WaitlistEntry
from config.errors import DomainError

from .models import Event, Seat
from .queries import WHEN_CHOICES, event_row, search_events
from .services import create_event


class IsOrganiser(BasePermission):
    message = "This page is for organisers."

    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == User.Role.ORGANISER


class FilterSerializer(serializers.Serializer):
    category = serializers.ChoiceField(choices=Event.Category.choices, required=False)
    city = serializers.CharField(max_length=60, required=False)
    when = serializers.ChoiceField(choices=WHEN_CHOICES, required=False)
    max_price = serializers.IntegerField(min_value=0, max_value=1_000_000, required=False)
    keyword = serializers.CharField(max_length=80, required=False)


@api_view(["GET"])
def event_list(request):
    data = FilterSerializer(data=request.query_params)
    data.is_valid(raise_exception=True)
    filters = data.validated_data

    # Short cache: seats left may lag by a few seconds here. The seat map and
    # the booking itself never read from this cache.
    key = "events:" + hashlib.sha256(repr(sorted(filters.items())).encode()).hexdigest()
    ttl = settings.EVENT_LIST_CACHE_SECONDS
    rows = cache.get(key) if ttl else None
    if rows is None:
        rows = [event_row(event) for event in search_events(**filters)[:100]]
        if ttl:
            cache.set(key, rows, ttl)
    return Response({"events": rows})


@api_view(["GET"])
def filter_options(request):
    cities = (
        Event.objects.filter(starts_at__gt=timezone.now())
        .order_by("city")
        .values_list("city", flat=True)
        .distinct()
    )
    return Response({"cities": list(cities), "categories": Event.Category.values})


@api_view(["GET"])
def event_detail(request, event_id):
    event = get_object_or_404(Event, id=event_id)
    sections = event.sections.annotate(
        seats_left=Count("seats", filter=Q(seats__status=Seat.Status.AVAILABLE))
    )
    return Response(
        {
            "id": event.id,
            "title": event.title,
            "description": event.description,
            "category": event.category,
            "city": event.city,
            "venue": event.venue,
            "starts_at": event.starts_at.isoformat(),
            "on_sale": event.on_sale,
            "max_seats": settings.MAX_SEATS_PER_EVENT,
            "sections": [
                {"id": s.id, "name": s.name, "price": s.price, "seats_left": s.seats_left}
                for s in sections
            ],
        }
    )


@api_view(["GET"])
def event_seats(request, event_id):
    get_object_or_404(Event, id=event_id)
    now = timezone.now()
    return Response(
        {
            "seats": [
                {
                    "id": seat.id,
                    "section": seat.section_id,
                    "row": seat.row,
                    "number": seat.number,
                    "status": "available" if seat.is_open(now) else seat.status,
                }
                for seat in Seat.objects.filter(event_id=event_id)
            ]
        }
    )


class SectionSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=40)
    price = serializers.IntegerField(min_value=1, max_value=200_000)
    rows = serializers.IntegerField(min_value=1, max_value=30)
    seats_per_row = serializers.IntegerField(min_value=1, max_value=30)


class EventSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=140)
    description = serializers.CharField(max_length=4000, allow_blank=True, default="")
    category = serializers.ChoiceField(choices=Event.Category.choices)
    city = serializers.CharField(max_length=60)
    venue = serializers.CharField(max_length=140)
    starts_at = serializers.DateTimeField()
    sections = SectionSerializer(many=True, allow_empty=False, max_length=6)

    def validate_starts_at(self, value):
        if value <= timezone.now():
            raise serializers.ValidationError("Choose a time in the future.")
        return value

    def validate_sections(self, value):
        names = [section["name"].lower() for section in value]
        if len(names) != len(set(names)):
            raise serializers.ValidationError("Each section needs a different name.")
        return value


@api_view(["GET", "POST"])
@permission_classes([IsOrganiser])
def organiser_events(request):
    if request.method == "POST":
        data = EventSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        event = create_event(request.user, **data.validated_data)
        return Response({"id": event.id}, status=201)

    events = (
        Event.objects.filter(organiser=request.user)
        .annotate(
            total=Count("seats"), sold=Count("seats", filter=Q(seats__status=Seat.Status.BOOKED))
        )
        .order_by("starts_at")
    )
    return Response(
        {
            "events": [
                {
                    "id": e.id,
                    "title": e.title,
                    "city": e.city,
                    "starts_at": e.starts_at.isoformat(),
                    "total": e.total,
                    "sold": e.sold,
                }
                for e in events
            ]
        }
    )


@api_view(["GET"])
@permission_classes([IsOrganiser])
def organiser_dashboard(request, event_id):
    event = get_object_or_404(Event, id=event_id, organiser=request.user)
    tickets = BookingSeat.objects.filter(
        booking__event=event, active=True, booking__status=Booking.Status.CONFIRMED
    )
    totals = tickets.aggregate(
        revenue=Sum("price"), checked_in=Count("id", filter=Q(checked_in_at__isnull=False))
    )
    revenue = dict(tickets.values_list("seat__section").annotate(total=Sum("price")).order_by())
    waiting = dict(
        WaitlistEntry.objects.filter(section__event=event, status=WaitlistEntry.Status.WAITING)
        .values_list("section")
        .annotate(n=Count("id"))
        .order_by()
    )
    sections = event.sections.annotate(
        total=Count("seats"),
        sold=Count("seats", filter=Q(seats__status=Seat.Status.BOOKED)),
        held=Count("seats", filter=Q(seats__status=Seat.Status.HELD)),
    )
    today = timezone.localdate()
    by_day = dict(
        tickets.filter(booking__confirmed_at__date__gte=today - timedelta(days=13))
        .annotate(day=TruncDate("booking__confirmed_at"))
        .values_list("day")
        .annotate(n=Count("id"))
        .order_by()
    )
    return Response(
        {
            "id": event.id,
            "title": event.title,
            "city": event.city,
            "venue": event.venue,
            "starts_at": event.starts_at.isoformat(),
            "revenue": totals["revenue"] or 0,
            "checked_in": totals["checked_in"],
            "sections": [
                {
                    "id": s.id,
                    "name": s.name,
                    "price": s.price,
                    "total": s.total,
                    "sold": s.sold,
                    "held": s.held,
                    "waiting": waiting.get(s.id, 0),
                    "revenue": revenue.get(s.id, 0),
                }
                for s in sections
            ],
            "sales_by_day": [
                {"day": day.isoformat(), "tickets": by_day.get(day, 0)}
                for day in (today - timedelta(days=back) for back in range(13, -1, -1))
            ],
            "door_staff": list(event.door_staff.values("id", "name", "email")),
        }
    )


@api_view(["POST", "DELETE"])
@permission_classes([IsOrganiser])
def door_staff(request, event_id):
    event = get_object_or_404(Event, id=event_id, organiser=request.user)
    email = str(request.data.get("email", "")).lower().strip()
    user = User.objects.filter(email=email).first()
    if user is None:
        raise DomainError("No account uses that email. Ask them to sign up first.")
    if request.method == "POST":
        event.door_staff.add(user)
    else:
        event.door_staff.remove(user)
    return Response({"door_staff": list(event.door_staff.values("id", "name", "email"))})
