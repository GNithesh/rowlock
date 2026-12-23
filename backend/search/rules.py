"""Keyword parser with no AI.

It does two jobs: the fallback when Groq is off or down, and the baseline the
LLM has to beat in the evaluation.
"""
import re

CITY_ALIASES = {
    "chennai": "Chennai",
    "madras": "Chennai",
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "kolkata": "Kolkata",
    "calcutta": "Kolkata",
    "kochi": "Kochi",
    "cochin": "Kochi",
    "goa": "Goa",
    "jaipur": "Jaipur",
}

CATEGORY_WORDS = {
    "music": ["music", "concert", "concerts", "gig", "gigs", "band", "bands", "singer"],
    "comedy": ["comedy", "comedian", "comedians", "stand-up", "standup", "stand up", "improv"],
    "theatre": ["theatre", "theater", "play", "plays", "drama", "musical"],
    "dance": ["dance", "dancing", "ballet", "bharatanatyam", "kathak"],
    "sports": ["sports", "sport", "match", "football", "cricket", "kabaddi", "badminton"],
    "workshop": ["workshop", "workshops", "class", "classes", "pottery"],
}

WHEN_PHRASES = [
    ("this_weekend", ["this weekend", "weekend"]),
    ("next_week", ["next week"]),
    ("this_week", ["this week"]),
    ("this_month", ["this month"]),
    ("tomorrow", ["tomorrow"]),
    ("today", ["today", "tonight"]),
]

PRICE = re.compile(
    r"(?:under|below|less than|within|upto|up to|max|at most)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*)", re.I
)


def _has(text, phrase):
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text) is not None


def parse(query):
    text = query.lower()
    filters = {}
    for alias, city in CITY_ALIASES.items():
        if _has(text, alias):
            filters["city"] = city
            break
    for category, words in CATEGORY_WORDS.items():
        if any(_has(text, word) for word in words):
            filters["category"] = category
            break
    for when, phrases in WHEN_PHRASES:
        if any(_has(text, phrase) for phrase in phrases):
            filters["when"] = when
            break
    price = PRICE.search(text)
    if price:
        filters["max_price"] = int(price.group(1).replace(",", ""))
    # One plain word that matched nothing is most likely a title or artist.
    if not filters and len(text.split()) <= 3 and text.strip():
        filters["keyword"] = query.strip()
    return filters
