"""Settings for benchmarks only. Always points at a separate database."""
import os

from .settings import *  # noqa: F401,F403
from .settings import DATABASES

DATABASES["default"]["NAME"] = "rowlock_bench"
DEBUG = False
LOGGING["root"]["level"] = "ERROR"  # noqa: F405
HOLD_SEATS_FUNCTION = {
    "naive": "benchmarks.strategies.hold_naive",
    "lock": "benchmarks.strategies.hold_lock_only",
    "final": "bookings.services.hold_seats",
}[os.getenv("STRATEGY", "final")]
