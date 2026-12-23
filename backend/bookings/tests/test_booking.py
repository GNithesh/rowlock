import json
import threading
from datetime import timedelta

from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from bookings import payments, services
from bookings.models import Booking, BookingSeat, Payment, WaitlistEntry, WebhookEvent
from config.errors import DomainError
from events.models import Seat
from events.services import create_event


def make_user(name, **extra):
    return User.objects.create_user(f"{name}@test.in", "long-password-1", name=name, **extra)


def make_event(organiser, rows=1, per_row=4, days=5):
    return create_event(
        organiser,
        [{"name": "Stalls", "price": 500, "rows": rows, "seats_per_row": per_row}],
        title="Show", category="music", city="Chennai", venue="Hall",
        starts_at=timezone.now() + timedelta(days=days),
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def lapse(booking):
    Booking.objects.filter(pk=booking.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    Seat.objects.filter(items__booking=booking).update(
        hold_expires_at=timezone.now() - timedelta(seconds=1)
    )


def pay(user, booking):
    payment = payments.start_payment(user, booking.code)
    return payments.simulate_provider(payment.ref, "succeeded")


class Base:
    def setUp(self):
        self.organiser = make_user("org", role="organiser")
        self.asha, self.ben = make_user("asha"), make_user("ben")
        self.event = make_event(self.organiser)
        self.seats = list(self.event.seats.order_by("id"))

    def status(self, seat):
        return Seat.objects.get(pk=seat.pk).status


class HoldTests(Base, TestCase):
    def test_hold_then_pay_gives_tickets(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        self.assertEqual(self.status(self.seats[0]), "held")
        self.assertEqual(pay(self.asha, booking), "confirmed")
        self.assertEqual(self.status(self.seats[0]), "booked")
        data = client_for(self.asha).get(f"/api/bookings/{booking.code}").json()
        self.assertEqual(data["status"], "confirmed")
        self.assertEqual(len(data["seats"][0]["ticket_code"]), 12)

    def test_ticket_code_is_hidden_until_paid(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        data = client_for(self.asha).get(f"/api/bookings/{booking.code}").json()
        self.assertIsNone(data["seats"][0]["ticket_code"])

    def test_one_taken_seat_blocks_the_whole_request(self):
        services.hold_seats(self.asha, self.event.id, [self.seats[1].id])
        with self.assertRaises(services.SeatsTaken) as caught:
            services.hold_seats(self.ben, self.event.id, [s.id for s in self.seats[:3]])
        self.assertEqual(caught.exception.extra["seat_ids"], [self.seats[1].id])
        self.assertEqual(self.status(self.seats[0]), "available")

    def test_lapsed_hold_can_be_taken_before_the_sweep(self):
        first = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        lapse(first)
        second = services.hold_seats(self.ben, self.event.id, [self.seats[0].id])
        first.refresh_from_db()
        self.assertEqual((first.status, second.status), ("expired", "pending"))

    def test_seat_limit_counts_earlier_bookings(self):
        event = make_event(self.organiser, per_row=10)
        ids = list(event.seats.values_list("id", flat=True))
        pay(self.asha, services.hold_seats(self.asha, event.id, ids[:4]))
        with self.assertRaisesMessage(DomainError, "already have 4"):
            services.hold_seats(self.asha, event.id, ids[4:7])

    def test_only_one_open_hold_per_event(self):
        first = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        with self.assertRaises(DomainError) as caught:
            services.hold_seats(self.asha, self.event.id, [self.seats[1].id])
        self.assertEqual(caught.exception.extra["booking"], first.code)

    def test_seat_from_another_event_is_rejected(self):
        other = make_event(self.organiser)
        with self.assertRaises(DomainError):
            services.hold_seats(self.asha, self.event.id, [other.seats.first().id])

    def test_database_refuses_a_double_booking_even_without_the_service(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        with self.assertRaises(IntegrityError), transaction.atomic():
            BookingSeat.objects.create(booking=booking, seat=self.seats[0], price=1)


class PaymentTests(Base, TestCase):
    def send(self, **data):
        body = json.dumps(data).encode()
        return self.client.post(
            "/api/payments/webhook", body, content_type="application/json",
            headers={"X-Signature": payments.sign(body)},
        )

    def hold_and_open_payment(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        return booking, payments.start_payment(self.asha, booking.code)

    def test_forged_webhook_is_rejected(self):
        booking, payment = self.hold_and_open_payment()
        response = self.client.post(
            "/api/payments/webhook",
            {"id": "e", "type": "payment.succeeded", "payment_ref": payment.ref, "amount": 500},
            content_type="application/json", headers={"X-Signature": "nope"},
        )
        self.assertEqual(response.status_code, 401)
        booking.refresh_from_db()
        self.assertEqual(booking.status, "pending")

    def test_repeated_webhook_is_applied_once(self):
        _, payment = self.hold_and_open_payment()
        data = {"id": "evt_1", "type": "payment.succeeded", "payment_ref": payment.ref, "amount": 500}
        with self.captureOnCommitCallbacks(execute=True):
            results = [self.send(**data).json()["result"] for _ in range(5)]
        self.assertEqual(results, ["confirmed"] + ["duplicate"] * 4)
        self.assertEqual(len(mail.outbox), 1)

    def test_wrong_amount_is_rejected_and_can_be_retried(self):
        _, payment = self.hold_and_open_payment()
        data = {"id": "evt_1", "type": "payment.succeeded", "payment_ref": payment.ref}
        self.assertEqual(self.send(**data, amount=1).status_code, 400)
        self.assertEqual(WebhookEvent.objects.count(), 0)
        self.assertEqual(self.send(**data, amount=500).json()["result"], "confirmed")

    def test_payment_after_expiry_is_refunded(self):
        booking, payment = self.hold_and_open_payment()
        lapse(booking)
        services.sweep()
        self.assertEqual(payments.simulate_provider(payment.ref, "succeeded"), "refunded")
        self.assertEqual(self.status(self.seats[0]), "available")

    def test_pressing_pay_twice_opens_one_payment(self):
        booking, payment = self.hold_and_open_payment()
        self.assertEqual(payments.start_payment(self.asha, booking.code).ref, payment.ref)

    def test_failed_payment_can_be_retried(self):
        booking, payment = self.hold_and_open_payment()
        self.assertEqual(payments.simulate_provider(payment.ref, "failed"), "failed")
        self.assertEqual(pay(self.asha, booking), "confirmed")

    def test_cannot_touch_someone_elses_booking(self):
        booking, payment = self.hold_and_open_payment()
        ben = client_for(self.ben)
        self.assertEqual(ben.get(f"/api/bookings/{booking.code}").status_code, 404)
        for action in ("release", "cancel", "pay"):
            self.assertEqual(ben.post(f"/api/bookings/{booking.code}/{action}").status_code, 404)
        self.assertEqual(ben.post(f"/api/gateway/{payment.ref}").status_code, 404)


class WaitlistTests(Base, TestCase):
    def setUp(self):
        super().setUp()
        self.event = make_event(self.organiser, per_row=1)
        self.seat = self.event.seats.get()
        self.section = self.event.sections.get()

    def sold_out(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seat.id])
        pay(self.asha, booking)
        return booking

    def test_cannot_join_while_seats_are_free(self):
        with self.assertRaises(DomainError):
            services.join_waitlist(self.ben, self.section.id)

    def test_cancelled_seat_goes_to_the_first_person_waiting(self):
        booking = self.sold_out()
        cara = make_user("cara")
        entry = services.join_waitlist(self.ben, self.section.id)
        services.join_waitlist(cara, self.section.id)
        services.cancel_booking(self.asha, booking.code)

        entry.refresh_from_db()
        self.assertEqual((entry.status, entry.offer.user), ("offered", self.ben))
        self.assertEqual(self.status(self.seat), "held")
        self.assertEqual(booking.payments.get().status, Payment.Status.REFUNDED)
        with self.assertRaises(services.SeatsTaken):
            services.hold_seats(cara, self.event.id, [self.seat.id])

        pay(self.ben, entry.offer)
        entry.refresh_from_db()
        self.assertEqual(entry.status, "accepted")

    def test_ignored_offer_passes_to_the_next_person(self):
        booking = self.sold_out()
        cara = make_user("cara")
        first = services.join_waitlist(self.ben, self.section.id)
        second = services.join_waitlist(cara, self.section.id)
        services.cancel_booking(self.asha, booking.code)
        first.refresh_from_db()
        lapse(first.offer)
        services.sweep()
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.status, second.status), ("closed", "offered"))

    def test_sweep_offers_a_seat_that_was_freed_just_before_joining(self):
        WaitlistEntry.objects.create(user=self.ben, section=self.section)
        self.assertEqual(services.sweep(), {"expired": 0, "offered": 1})

    def test_cannot_join_twice(self):
        self.sold_out()
        services.join_waitlist(self.ben, self.section.id)
        with self.assertRaisesMessage(DomainError, "already on"):
            services.join_waitlist(self.ben, self.section.id)

    def test_waitlist_api_shows_position(self):
        self.sold_out()
        services.join_waitlist(make_user("cara"), self.section.id)
        services.join_waitlist(self.ben, self.section.id)
        entries = client_for(self.ben).get("/api/waitlist").json()["entries"]
        self.assertEqual(entries[0]["ahead"], 1)


class DoorTests(Base, TestCase):
    def setUp(self):
        super().setUp()
        self.booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        pay(self.asha, self.booking)
        self.code = self.booking.items.get().ticket_code

    def scan(self, user, code=None, event=None):
        return client_for(user).post(
            "/api/check-in",
            {"event_id": (event or self.event).id, "code": code or self.code}, format="json",
        )

    def test_ticket_works_once(self):
        first, second = self.scan(self.organiser), self.scan(self.organiser)
        self.assertEqual((first.status_code, first.json()["seat"]), (200, "A1"))
        self.assertEqual((second.status_code, second.json()["code"]), (409, "already_used"))

    def test_only_the_door_team_can_scan(self):
        self.assertEqual(self.scan(self.ben).status_code, 403)
        self.event.door_staff.add(self.ben)
        self.assertEqual(self.scan(self.ben).status_code, 200)

    def test_ticket_for_another_event_is_refused(self):
        self.assertEqual(self.scan(self.organiser, event=make_event(self.organiser)).status_code, 400)

    def test_cancelled_ticket_is_refused(self):
        services.cancel_booking(self.asha, self.booking.code)
        self.assertEqual(self.scan(self.organiser).json()["code"], "void_ticket")

    def test_used_ticket_cannot_be_cancelled(self):
        self.scan(self.organiser)
        with self.assertRaisesMessage(DomainError, "already been used"):
            services.cancel_booking(self.asha, self.booking.code)

    def test_no_cancelling_on_the_day(self):
        self.event.starts_at = timezone.now() + timedelta(hours=3)
        self.event.save()
        with self.assertRaisesMessage(DomainError, "24 hours"):
            services.cancel_booking(self.asha, self.booking.code)


class RaceTests(Base, TransactionTestCase):
    """Real threads, real connections and real commits."""

    def race(self, jobs):
        barrier, results = threading.Barrier(len(jobs)), [None] * len(jobs)

        def run(index, job):
            try:
                barrier.wait()
                results[index] = job()
            except Exception as error:
                results[index] = error
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=item) for item in enumerate(jobs)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def test_twenty_people_one_seat(self):
        users = [make_user(f"u{i}") for i in range(20)]
        seat = self.seats[0].id
        results = self.race(
            [lambda u=u: services.hold_seats(u, self.event.id, [seat]) for u in users]
        )
        self.assertEqual(sum(isinstance(r, Booking) for r in results), 1)
        self.assertEqual(sum(isinstance(r, services.SeatsTaken) for r in results), 19)

    def test_overlapping_picks_in_opposite_order_do_not_deadlock(self):
        ids = [seat.id for seat in self.seats]
        for _ in range(10):
            results = self.race(
                [
                    lambda: services.hold_seats(self.asha, self.event.id, ids[:3]),
                    lambda: services.hold_seats(self.ben, self.event.id, ids[:0:-1]),
                ]
            )
            winners = [r for r in results if isinstance(r, Booking)]
            self.assertEqual(len(winners), 1, results)
            services.release_hold(winners[0].user, winners[0].code)

    def test_two_tabs_cannot_pass_the_one_hold_rule(self):
        results = self.race(
            [lambda s=s: services.hold_seats(self.asha, self.event.id, [s.id]) for s in self.seats]
        )
        self.assertEqual(sum(isinstance(r, Booking) for r in results), 1, results)

    def test_same_webhook_at_the_same_moment(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        payment = payments.start_payment(self.asha, booking.code)
        body = json.dumps(
            {"id": "evt", "type": "payment.succeeded", "payment_ref": payment.ref, "amount": 500}
        ).encode()
        results = self.race([lambda: payments.handle_webhook(body, payments.sign(body))] * 8)
        self.assertEqual(sorted(results), ["confirmed"] + ["duplicate"] * 7)

    def test_payment_and_expiry_at_the_same_moment(self):
        for _ in range(10):
            booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
            payment = payments.start_payment(self.asha, booking.code)
            lapse(booking)
            paid, _swept = self.race(
                [lambda: payments.simulate_provider(payment.ref, "succeeded"), services.sweep]
            )
            booking.refresh_from_db()
            payment.refresh_from_db()
            outcome = (paid, booking.status, payment.status, self.status(self.seats[0]))
            self.assertIn(
                outcome,
                [
                    ("confirmed", "confirmed", "succeeded", "booked"),
                    ("refunded", "expired", "refunded", "available"),
                ],
            )
            if paid == "confirmed":
                services.cancel_booking(self.asha, booking.code)

    def test_one_ticket_scanned_at_two_gates(self):
        booking = services.hold_seats(self.asha, self.event.id, [self.seats[0].id])
        pay(self.asha, booking)
        code = booking.items.get().ticket_code
        results = self.race(
            [lambda: services.check_in(self.organiser, self.event.id, code)] * 6
        )
        self.assertEqual(sum(isinstance(r, BookingSeat) for r in results), 1, results)
