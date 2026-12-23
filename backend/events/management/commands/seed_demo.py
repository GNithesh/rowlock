"""Fill an empty database with demo accounts, events and past sales."""
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from bookings.models import Booking, BookingSeat, Payment
from events.models import Event, Seat
from events.services import create_event

PASSWORD = "rowlock-demo"

# title, category, city, venue, days ahead, hour, share sold, sections, description
# section = (name, price, rows, seats per row)
EVENTS = [
    ("Late Night Filter Coffee", "comedy", "Chennai", "Alwarpet Black Box", 2, 20, 0.93,
     [("Front", 799, 2, 12), ("Middle", 599, 4, 14), ("Back", 399, 3, 14)],
     "Four stand-up comics on landlords, in-laws and the 6 am suprabhatam. In Tamil and English."),
    ("The Monsoon Quartet", "music", "Mumbai", "Harbour Hall", 3, 19, 0.55,
     [("Stalls", 1800, 5, 16), ("Circle", 1200, 4, 18), ("Gallery", 700, 3, 18)],
     "An evening of jazz standards and originals for sax, bass, drums and tabla."),
    ("Tughlaq's Last Map", "theatre", "Bengaluru", "Cubbon Playhouse", 4, 18, 0.4,
     [("Stalls", 950, 6, 14), ("Balcony", 550, 4, 16)],
     "A new play about a court mapmaker who is told to move the capital again."),
    ("Throw Your First Pot", "workshop", "Pune", "Mud House Studio", 5, 11, 0.6,
     [("Wheel", 1450, 3, 6)],
     "A three-hour pottery class for beginners. Clay, firing and an apron are included."),
    ("Raidwala Cup: Pune v Jaipur", "sports", "Pune", "Shivneri Indoor Arena", 6, 19, 0.7,
     [("Mat side", 1500, 2, 20), ("Lower", 800, 6, 20), ("Upper", 350, 6, 20)],
     "The second kabaddi semi-final. Gates open an hour before the first raid."),
    ("Margazhi Mornings", "music", "Chennai", "Mylapore Sabha", 1, 7, 0.8,
     [("Front", 600, 4, 14), ("Rear", 250, 6, 16)],
     "A carnatic vocal concert with violin and mridangam. Coffee from 6.30 am."),
    ("Second Marriage, First Mic", "comedy", "Bengaluru", "Indiranagar Basement", 9, 21, 0.3,
     [("Tables", 899, 3, 8), ("Standing rail", 499, 2, 12)],
     "A solo stand-up hour about starting over at forty."),
    ("Anklets and Asphalt", "dance", "Chennai", "Besant Nagar Open Stage", 11, 18, 0.35,
     [("Mats", 300, 4, 14), ("Chairs", 650, 5, 14)],
     "Bharatanatyam meets street dance in a seventy-minute piece for nine dancers."),
    ("Loud Fern", "music", "Bengaluru", "Warehouse 12", 12, 20, 0.45,
     [("Floor", 1100, 6, 18), ("Mezzanine", 1600, 2, 16)],
     "The indie rock five-piece plays its second album from start to finish."),
    ("Hamlet, Platform No. 4", "theatre", "Mumbai", "Byculla Shed", 14, 19, 0.25,
     [("Stalls", 1000, 6, 16), ("Benches", 450, 4, 16)],
     "Shakespeare in Hindi and English, set in a railway waiting room."),
    ("Kathak in the Round", "dance", "Kolkata", "Lake Road Pavilion", 16, 18, 0.2,
     [("Inner ring", 900, 3, 16), ("Outer ring", 500, 4, 18)],
     "Two generations of dancers trade rhythm cycles, with the audience on every side."),
    ("Sunday League Final", "sports", "Kolkata", "Maidan Ground 3", 18, 16, 0.15,
     [("Touchline", 250, 3, 20), ("Stand", 150, 6, 20)],
     "Amateur football at its most serious. Halftime includes free lebu cha."),
    ("Street Photography Walk", "workshop", "Delhi", "Chandni Chowk Gate", 20, 8, 0.5,
     [("Group", 1200, 2, 8)],
     "Four hours, two mentors and one lens. Bring any camera, including your phone."),
    ("Qawwali at the Stepwell", "music", "Delhi", "Mehrauli Stepwell", 23, 19, 0.3,
     [("Steps", 750, 6, 16), ("Terrace", 1400, 2, 14)],
     "Eleven voices, two harmoniums and very good acoustics."),
    ("Improv Against Humanity's Boss", "comedy", "Hyderabad", "Jubilee Loft", 7, 20, 0.5,
     [("Front", 650, 3, 12), ("Back", 400, 4, 12)],
     "Improvised comedy built from the worst emails the audience has received."),
]


class Command(BaseCommand):
    help = "Create demo accounts and events. Does nothing if events already exist."

    @transaction.atomic
    def handle(self, **_):
        if Event.objects.exists():
            self.stdout.write("Events already exist, so nothing was added.")
            return
        rng = random.Random(7)
        organiser, _ = self.user("organiser@demo.in", "Nila Productions", "organiser")
        self.user("customer@demo.in", "Asha Raman")
        door, _ = self.user("door@demo.in", "Dev Kapoor")
        crowd = [self.user(f"guest{i}@demo.in", f"Guest {i}")[0] for i in range(1, 41)]

        today = timezone.localtime().replace(minute=0, second=0, microsecond=0)
        for title, category, city, venue, days, hour, share, sections, about in EVENTS:
            event = create_event(
                organiser,
                [dict(zip(("name", "price", "rows", "seats_per_row"), s)) for s in sections],
                title=title, category=category, city=city, venue=venue, description=about,
                starts_at=(today + timedelta(days=days)).replace(hour=hour),
            )
            event.door_staff.add(door)
            self.sell(event, share, crowd, rng)
        self.stdout.write(
            f"Added {len(EVENTS)} events. Password for every demo account: {PASSWORD}\n"
            "  customer@demo.in   books tickets\n"
            "  organiser@demo.in  runs events\n"
            "  door@demo.in       checks tickets at the door"
        )

    def user(self, email, name, role="customer"):
        user = User.objects.filter(email=email).first()
        if user:
            return user, False
        return User.objects.create_user(email, PASSWORD, name=name, role=role), True

    def sell(self, event, share, crowd, rng):
        """Sell runs of neighbouring seats. The first section goes completely
        for a nearly sold-out show, so the waitlist can be tried."""
        sections = list(event.sections.all())
        for index, section in enumerate(sections):
            seats = list(section.seats.order_by("id"))
            target = len(seats) if share > 0.9 and index == 0 else int(len(seats) * share)
            sold, position = 0, 0
            while sold < target and position < len(seats):
                size = min(rng.choice([1, 2, 2, 3, 4]), target - sold, len(seats) - position)
                gap_left = (len(seats) - position) - (target - sold)
                if gap_left > 0 and rng.random() > share:
                    position += min(size, gap_left)
                    continue
                self.book(event, seats[position : position + size], section.price, crowd, rng)
                sold += size
                position += size

    def book(self, event, seats, price, crowd, rng):
        when = timezone.now() - timedelta(days=int(13 * rng.random() ** 1.6), minutes=5)
        booking = Booking.objects.create(
            user=rng.choice(crowd), event=event, status=Booking.Status.CONFIRMED,
            total=price * len(seats), expires_at=when, confirmed_at=when,
        )
        BookingSeat.objects.bulk_create(
            BookingSeat(booking=booking, seat=seat, price=price) for seat in seats
        )
        Payment.objects.create(
            booking=booking, ref=f"seed_{booking.code}", amount=booking.total, status="succeeded"
        )
        Seat.objects.filter(id__in=[seat.id for seat in seats]).update(status=Seat.Status.BOOKED)
