from django.conf import settings
from django.db import models
from django.utils import timezone


class Event(models.Model):
    class Category(models.TextChoices):
        MUSIC = "music"
        COMEDY = "comedy"
        THEATRE = "theatre"
        DANCE = "dance"
        SPORTS = "sports"
        WORKSHOP = "workshop"

    organiser = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="events"
    )
    door_staff = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="door_events"
    )
    title = models.CharField(max_length=140)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=12, choices=Category)
    city = models.CharField(max_length=60)
    venue = models.CharField(max_length=140)
    starts_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts_at", "id"]
        indexes = [
            models.Index(fields=["starts_at"]),
            models.Index(fields=["city", "starts_at"]),
            models.Index(fields=["category", "starts_at"]),
        ]

    def __str__(self):
        return self.title

    @property
    def on_sale(self):
        return self.starts_at > timezone.now()


class Section(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="sections")
    name = models.CharField(max_length=40)
    price = models.PositiveIntegerField(help_text="Whole rupees")
    rows = models.PositiveSmallIntegerField()
    seats_per_row = models.PositiveSmallIntegerField()
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["event", "name"], name="section_name_per_event")
        ]

    def __str__(self):
        return f"{self.event} / {self.name}"


class Seat(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "available"
        HELD = "held"
        BOOKED = "booked"

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="seats")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="seats")
    row = models.CharField(max_length=3)
    number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=10, choices=Status, default=Status.AVAILABLE)
    hold_expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["section", "row", "number"], name="seat_position"),
        ]
        indexes = [
            # Counting free seats is the most common read in the app.
            models.Index(
                fields=["section"],
                condition=models.Q(status="available"),
                name="seat_available_idx",
            )
        ]

    def __str__(self):
        return self.label

    @property
    def label(self):
        return f"{self.row}{self.number}"

    def is_open(self, now):
        """Free now, or held by someone whose time has run out."""
        return self.status == self.Status.AVAILABLE or (
            self.status == self.Status.HELD and self.hold_expires_at <= now
        )
