"""Load test the real HTTP server against real PostgreSQL.

    python -m benchmarks.run

Uses only the rowlock_bench database, which it empties. Results are written to
benchmarks/results.json. Run it on your own machine: numbers depend heavily on
hardware, and here the load generator shares the CPU with the server.
"""
import asyncio
import json
import os
import platform
import random
import signal
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_bench"

import aiohttp  # noqa: E402
import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.db.models import Count, Q  # noqa: E402
from django.utils import timezone  # noqa: E402

from accounts.models import User  # noqa: E402
from events.models import Seat  # noqa: E402
from events.services import create_event  # noqa: E402

PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
USERS = 500
ROUNDS = 5
WORKERS = int(os.getenv("WORKERS", "2"))
CSRF = "a" * 32
CONSTRAINT = "one_active_booking_per_seat"


def reset(strategy):
    assert settings.DATABASES["default"]["NAME"] == "rowlock_bench"
    with connection.cursor() as cursor:
        cursor.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    call_command("migrate", verbosity=0)
    if strategy == "naive":
        # Take away the safety net too, to see what the plain code does alone.
        with connection.cursor() as cursor:
            cursor.execute(f"DROP INDEX {CONSTRAINT}")


def make_people():
    User.objects.bulk_create(
        User(username=f"u{i}@b.in", email=f"u{i}@b.in", name=f"U{i}", password="!")
        for i in range(USERS)
    )
    cookies = []
    for user in User.objects.order_by("id"):
        session = SessionStore()
        session[SESSION_KEY] = str(user.pk)
        session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
        session[HASH_SESSION_KEY] = user.get_session_auth_hash()
        session.create()
        cookies.append({"sessionid": session.session_key, "csrftoken": CSRF})
    return cookies


def make_event(seats):
    event = create_event(
        User.objects.order_by("id").first(),
        [{"name": "Stalls", "price": 500, "rows": seats // 10 or 1, "seats_per_row": min(seats, 10)}],
        title="Bench", category="music", city="Chennai", venue="Hall",
        starts_at=timezone.now() + timedelta(days=5),
    )
    return event.id, list(event.seats.values_list("id", flat=True))


class Server:
    def __init__(self, **env):
        self.env = {**os.environ, **env}

    def __enter__(self):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "config.asgi:application", "-k",
             "uvicorn_worker.UvicornWorker", "-w", str(WORKERS), "-b", f"127.0.0.1:{PORT}",
             "--backlog", "2048", "--log-level", "error"],
            env=self.env, start_new_session=True, stderr=subprocess.DEVNULL,
        )
        import urllib.request

        for _ in range(100):
            try:
                urllib.request.urlopen(f"{BASE}/api/health", timeout=1)
                return self
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("Server did not start")

    def __exit__(self, *_):
        os.killpg(self.process.pid, signal.SIGTERM)
        self.process.wait()


async def fire(jobs, limit=0):
    """Run (method, path, cookies, body) jobs. limit=0 sends all at once."""
    connector = aiohttp.TCPConnector(limit=limit)
    timeout = aiohttp.ClientTimeout(total=120)
    async with aiohttp.ClientSession(
        connector=connector, timeout=timeout, cookie_jar=aiohttp.DummyCookieJar()
    ) as session:
        gate = asyncio.Semaphore(limit or len(jobs))

        async def one(method, path, cookies, body):
            headers = {"X-CSRFToken": CSRF}
            if cookies:
                headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
            async with gate:
                start = time.perf_counter()
                async with session.request(method, BASE + path, json=body, headers=headers) as r:
                    await r.read()
                    return r.status, (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        results = await asyncio.gather(*(one(*job) for job in jobs))
        return results, time.perf_counter() - start


def percentile(values, share):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(len(values) * share))])


def double_booked():
    return (
        Seat.objects.annotate(n=Count("items", filter=Q(items__active=True)))
        .filter(n__gt=1)
        .count()
    )


def rush(cookies, seats, pick):
    """All users click at once, repeated on a fresh event each round."""
    rng, times, statuses = random.Random(1), [], {}
    for _ in range(ROUNDS):
        event_id, seat_ids = make_event(seats)
        jobs = [
            ("POST", "/api/bookings", c, {"event_id": event_id, "seat_ids": rng.sample(seat_ids, pick)})
            for c in cookies
        ]
        results, _ = asyncio.run(fire(jobs))
        for status, ms in results:
            statuses[str(status)] = statuses.get(str(status), 0) + 1
            times.append(ms)
    return {
        "requests": len(times),
        "responses": statuses,
        "p50_ms": percentile(times, 0.5),
        "p95_ms": percentile(times, 0.95),
    }


def warm_up():
    asyncio.run(fire([("GET", "/api/events", None, None)] * 200, limit=20))


def main():
    results = {
        "machine": {
            "cpus": os.cpu_count(), "os": platform.system(), "python": platform.python_version(),
            "server_processes": WORKERS, "db_pool_per_process": settings.DB_POOL_SIZE,
        },
        "users_per_rush": USERS,
        "rounds": ROUNDS,
        "same_seat": {},
        "fifty_seat_show": {},
        "event_list": {},
    }
    for strategy in ("naive", "lock", "final"):
        for name, seats, pick in (("same_seat", 1, 1), ("fifty_seat_show", 50, 2)):
            reset(strategy)
            cookies = make_people()
            with Server(STRATEGY=strategy):
                warm_up()
                row = rush(cookies, seats, pick)
            row["seats_sold_twice"] = double_booked()
            row["seats_on_sale"] = seats * ROUNDS
            results[name][strategy] = row
            print(name, strategy, row, flush=True)

    reset("final")
    make_people()
    for _ in range(60):
        make_event(100)
    for label, seconds in (("no_cache", "0"), ("cached", "10")):
        with Server(EVENT_LIST_CACHE_SECONDS=seconds):
            warm_up()
            answers, took = asyncio.run(fire([("GET", "/api/events", None, None)] * 2000, limit=50))
        times = [ms for status, ms in answers if status == 200]
        results["event_list"][label] = {
            "ok": len(times), "per_second": round(len(times) / took),
            "p50_ms": percentile(times, 0.5), "p95_ms": percentile(times, 0.95),
        }
        print("event_list", label, results["event_list"][label], flush=True)

    path = Path(__file__).with_name("results.json")
    path.write_text(json.dumps(results, indent=2) + "\n")
    print(f"Saved {path}")


if __name__ == "__main__":
    main()
