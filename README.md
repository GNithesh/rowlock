# Rowlock

A ticket booking platform where 500 people can click the same seat at once and exactly one gets it.

Customers pick seats on a live map, pay on a test payment page and get QR tickets. Organisers create events and watch sales. Door staff scan tickets. The name comes from the row lock that protects each seat.

**Stack:** Python, Django, Django REST Framework, Channels, Celery, PostgreSQL, Redis, React, TypeScript, Docker, Groq

## Run it

You need Docker Desktop.

```bash
cp .env.example .env        # optional: add your Groq key
docker compose up --build
```

Open http://localhost:8080. Stop with Ctrl+C. `docker compose down -v` also deletes the data.

| Demo account | What it does |
|---|---|
| customer@demo.in | Books tickets |
| organiser@demo.in | Runs events |
| door@demo.in | Checks tickets |

The password for all three is `rowlock-demo`. The login page has a button for each.

To see live seat updates, open one event in a normal window and a private window, then hold a seat in one of them.

## Results

500 users click at the same moment, repeated for 5 rounds, against the real HTTP server and PostgreSQL.

| Everyone wants the same seat | Seats sold more than once | p95 response |
|---|---|---|
| Check, then write (no lock) | 5 of 5 | 1454 ms |
| Row lock | 0 of 5 | 1377 ms |
| Row lock with a check before it (used in the app) | 0 of 5 | 937 ms |

| 50-seat show, 2 random seats each | Seats sold more than once | p95 response |
|---|---|---|
| Check, then write (no lock) | 56 of 250 | 1315 ms |
| Row lock | 0 of 250 | 1545 ms |
| Row lock with a check before it (used in the app) | 0 of 250 | 1582 ms |

A 10-second Redis cache on the event list raised throughput from 440 to 741 requests per second and cut p95 from 179 ms to 132 ms.

These ran in Docker on a Mac that was also running the load generator, so the response times include queueing for CPU. Compare the rows with each other rather than reading them as production speed. The early check helped when everyone wanted one seat, but made no clear difference for the 50-seat show. The unlocked version ran with the database's uniqueness rule removed, to show what the plain code does alone. Raw output is in `backend/benchmarks/results.json`.

### Search

Typing "comedy in Chennai under 800" makes one Groq call that returns filters. The evaluation has 100 labelled searches: 40 for tuning the prompt and 60 kept for the final score. They cover typos, Hindi and Tamil in English letters, prices in words and attempts to misuse the prompt. A search counts as correct only if all five filters are right.

| Parser | All filters correct (60 test searches) |
|---|---|
| Keyword rules (baseline and fallback) | 43.3% |
| Groq, `openai/gpt-oss-20b` | 91.7% (55 of 60) |

The searches and their labels were written by hand for this project, so they show how the parsers compare, not how real visitors search.

## How a booking works

1. **Check without a lock.** In a rush almost everyone loses. Losers get their answer here and never queue.
2. **Lock.** `SELECT ... FOR UPDATE` on the chosen seats, always in id order so overlapping picks cannot deadlock. Then check again, because the first check may be out of date.
3. **Hold.** The seats are held for 5 minutes. A Celery job frees lapsed holds, and a lapsed seat can also be taken before the job runs.
4. **Pay.** Only a signed webhook confirms a booking, never the browser. Each notification id is stored under a unique index, so repeats do nothing. If money arrives after the seats have gone, it is refunded.
5. **Safety net.** A partial unique index allows one live booking per seat, so PostgreSQL would refuse a double booking even if the code above had a bug.

When a seat is released, it goes to the first person on the waitlist inside the same transaction, so nobody can grab it in between.

```
React ── HTTP ──> Django REST ──> PostgreSQL
  └── WebSocket ─> Channels <──── Redis <──── Celery (expiry, waitlist, email)
                      └─ search only ─> Groq
```

Where to look:

| File | What is in it |
|---|---|
| `backend/bookings/services.py` | Every rule that changes a seat |
| `backend/bookings/payments.py` | Webhook handling and the simulated provider |
| `backend/bookings/tests/test_booking.py` | Tests, including races with real threads |
| `backend/search/llm.py` | The only LLM call |
| `backend/benchmarks/run.py` | The load test |

## Develop without Docker (Mac)

```bash
brew install python@3.13 node@22 postgresql@16 redis
brew services start postgresql@16 && brew services start redis
export PATH="$(brew --prefix postgresql@16)/bin:$(brew --prefix node@22)/bin:$PATH"
psql postgres -c "CREATE ROLE rowlock LOGIN CREATEDB PASSWORD 'rowlock'"
createdb -O rowlock rowlock && createdb -O rowlock rowlock_bench

cd backend
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate && python manage.py seed_demo
python manage.py runserver
```

In a second Terminal tab, from `backend` with the environment activated:

```bash
celery -A config worker -B -l info
```

In a third, from `frontend`:

```bash
npm ci && npm run dev
```

Open http://localhost:5173.

## Test and measure

From `backend` with the environment activated:

```bash
python manage.py test
ulimit -n 8192 && python -m benchmarks.run      # about 2 minutes; empties rowlock_bench only

python manage.py eval_search --parser rules
python manage.py eval_search --parser groq --split dev --show-errors   # while tuning
python manage.py eval_search --parser groq --split test                # final score
```

Groq answers are saved as they arrive. If you hit the daily limit, run the same command the next day and it continues.

## Limits

- The payment provider is simulated and no money moves. A real one would replace `simulate_provider` and the `/pay` page, with its own signature check and refund call.
- Emails are printed in the worker's log.
- QR scanning needs a browser with `BarcodeDetector`, such as Chrome on a Mac. Typing the code works everywhere.
- Before going online, set `SECRET_KEY`, `PAYMENT_WEBHOOK_SECRET`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` and `SECURE_COOKIES=1`, and skip `seed_demo`.
