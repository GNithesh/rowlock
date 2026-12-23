from datetime import timedelta

from django.db.models import Count, IntegerField, Min, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Event, Seat, Section

WHEN_CHOICES = ["today", "tomorrow", "this_weekend", "this_week", "next_week", "this_month"]


def date_window(when, now=None):
    """Turn a named period into a [start, end) pair in local time."""
    now = timezone.localtime(now)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day = timedelta(days=1)
    monday = today - day * today.weekday()
    if when == "today":
        return now, today + day
    if when == "tomorrow":
        return today + day, today + 2 * day
    if when == "this_weekend":
        return max(now, monday + 5 * day), monday + 7 * day
    if when == "this_week":
        return now, monday + 7 * day
    if when == "next_week":
        return monday + 7 * day, monday + 14 * day
    if when == "this_month":
        return now, (today.replace(day=1) + 32 * day).replace(day=1)
    raise ValueError(when)


def search_events(category=None, city=None, when=None, max_price=None, keyword=None):
    """Upcoming events matching the filters, with lowest price and seats left."""
    available = (
        Seat.objects.filter(section__event=OuterRef("pk"), status=Seat.Status.AVAILABLE)
        .order_by()
        .values("section__event")
        .annotate(n=Count("id"))
        .values("n")
    )
    cheapest = (
        Section.objects.filter(event=OuterRef("pk"))
        .order_by()
        .values("event")
        .annotate(p=Min("price"))
        .values("p")
    )
    events = Event.objects.filter(starts_at__gt=timezone.now()).annotate(
        seats_left=Coalesce(Subquery(available, output_field=IntegerField()), 0),
        from_price=Subquery(cheapest, output_field=IntegerField()),
    )
    if category:
        events = events.filter(category=category)
    if city:
        events = events.filter(city__iexact=city)
    if when:
        start, end = date_window(when)
        events = events.filter(starts_at__gte=start, starts_at__lt=end)
    if max_price is not None:
        events = events.filter(from_price__lte=max_price)
    if keyword:
        events = events.filter(
            Q(title__icontains=keyword)
            | Q(description__icontains=keyword)
            | Q(venue__icontains=keyword)
        )
    return events


def event_row(event):
    return {
        "id": event.id,
        "title": event.title,
        "category": event.category,
        "city": event.city,
        "venue": event.venue,
        "starts_at": event.starts_at.isoformat(),
        "seats_left": event.seats_left,
        "from_price": event.from_price,
    }
