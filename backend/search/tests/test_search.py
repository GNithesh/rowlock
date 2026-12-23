import json
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import groq
import httpx
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from events.queries import date_window
from events.services import create_event, row_label
from search import rules


def reply(**filters):
    empty = dict.fromkeys(["category", "city", "when", "max_price", "keyword"])
    message = SimpleNamespace(content=json.dumps({**empty, **filters}))
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@override_settings(GROQ_API_KEY="test-key")
class SearchTests(TestCase):
    def setUp(self):
        cache.clear()
        patcher = patch("search.llm.groq.Groq")
        self.create = patcher.start().return_value.chat.completions.create
        self.addCleanup(patcher.stop)

    def search(self, query="comedy in chennai"):
        return self.client.post(
            "/api/search", {"query": query}, content_type="application/json"
        ).json()

    def test_uses_the_model_and_drops_empty_filters(self):
        self.create.return_value = reply(category="comedy", max_price=800)
        self.assertEqual(
            self.search(),
            {"filters": {"category": "comedy", "max_price": 800}, "parsed_by": "ai"},
        )

    def test_same_search_is_cached(self):
        self.create.return_value = reply(city="Chennai")
        self.search("Comedy  in Chennai")
        self.search("comedy in chennai")
        self.assertEqual(self.create.call_count, 1)

    def test_falls_back_when_groq_is_down(self):
        self.create.side_effect = groq.APIConnectionError(request=httpx.Request("POST", "http://x"))
        self.assertEqual(
            self.search(),
            {"filters": {"category": "comedy", "city": "Chennai"}, "parsed_by": "rules"},
        )

    def test_falls_back_when_the_model_returns_nonsense(self):
        self.create.return_value = reply(category="hacking")
        self.assertEqual(self.search()["parsed_by"], "rules")

    def test_falls_back_when_the_model_returns_no_object(self):
        self.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="[]"))]
        )
        self.assertEqual(self.search()["parsed_by"], "rules")

    def test_empty_search_is_rejected(self):
        response = self.client.post("/api/search", {}, content_type="application/json")
        self.assertEqual(response.status_code, 400)


class FilterTests(TestCase):
    def test_rules_parser(self):
        self.assertEqual(
            rules.parse("stand-up in Bangalore this weekend under ₹1,200"),
            {"city": "Bengaluru", "category": "comedy", "when": "this_weekend", "max_price": 1200},
        )

    def test_weekend_window(self):
        def local(*args):
            return timezone.make_aware(datetime(*args))

        wednesday, sunday = local(2026, 12, 23, 10), local(2026, 12, 27, 10)
        self.assertEqual(
            date_window("this_weekend", wednesday), (local(2026, 12, 26), local(2026, 12, 28))
        )
        self.assertEqual(date_window("this_weekend", sunday), (sunday, local(2026, 12, 28)))
        self.assertEqual(date_window("this_month", wednesday)[1], local(2027, 1, 1))

    def test_event_list_filters_and_counts(self):
        cache.clear()
        organiser = User.objects.create_user("o@test.in", "long-password-1", name="O")
        create_event(
            organiser,
            [
                {"name": "A", "price": 900, "rows": 1, "seats_per_row": 5},
                {"name": "B", "price": 300, "rows": 1, "seats_per_row": 5},
            ],
            title="Jazz night", category="music", city="Mumbai", venue="Hall",
            starts_at=timezone.now() + timezone.timedelta(days=3),
        )
        found = self.client.get("/api/events?city=mumbai&max_price=300&keyword=jazz").json()
        self.assertEqual((found["events"][0]["from_price"], found["events"][0]["seats_left"]), (300, 10))
        self.assertEqual(self.client.get("/api/events?max_price=299").json()["events"], [])
        self.assertEqual(self.client.get("/api/events?when=someday").status_code, 400)

    def test_row_labels(self):
        self.assertEqual([row_label(i) for i in (0, 25, 26, 51, 52)], ["A", "Z", "AA", "AZ", "BA"])

    def test_customers_cannot_create_events(self):
        self.client.force_login(User.objects.create_user("c@test.in", "long-password-1", name="C"))
        response = self.client.post("/api/organiser/events", {}, content_type="application/json")
        self.assertEqual(response.status_code, 403)
