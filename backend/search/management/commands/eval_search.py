"""Score the search parser on labelled queries.

    python manage.py eval_search --parser rules
    python manage.py eval_search --parser groq --split dev     # while tuning the prompt
    python manage.py eval_search --parser groq --split test    # once, at the end

Every answer is saved as it arrives. If Groq's daily limit stops the run, run
the same command again later and it continues where it stopped.
"""
import json
import time
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from search import llm, rules

EVALS = Path(__file__).resolve().parents[2] / "evals"
FIELDS = ["category", "city", "when", "max_price", "keyword"]


def same(want, got):
    if isinstance(want, str) and isinstance(got, str):
        return want.strip().lower() == got.strip().lower()
    return want == got


def percentile(values, share):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * share))]


class Command(BaseCommand):
    help = "Score the search parser on labelled queries."

    def add_arguments(self, parser):
        parser.add_argument("--parser", choices=["rules", "groq"], default="rules")
        parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
        parser.add_argument("--delay", type=float, default=7, help="seconds between Groq calls")
        parser.add_argument("--show-errors", action="store_true")

    def handle(self, *, parser, split, delay, show_errors, **_):
        lines = (EVALS / "queries.jsonl").read_text().splitlines()
        cases = [json.loads(line) for line in lines if line.strip()]
        cases = [case for case in cases if split in ("all", case["split"])]
        run = self.run_rules(cases) if parser == "rules" else self.run_groq(cases, delay)
        self.report(cases, run, parser, split, show_errors)

    def run_rules(self, cases):
        run = {}
        for case in cases:
            start = time.perf_counter()
            got = rules.parse(case["q"])
            run[case["q"]] = {"got": got, "ms": (time.perf_counter() - start) * 1000}
        return run

    def run_groq(self, cases, delay):
        if not settings.GROQ_API_KEY:
            raise CommandError("Set GROQ_API_KEY in .env first.")
        name = f"groq-{settings.GROQ_MODEL.replace('/', '-')}-{llm.prompt_version()}.jsonl"
        path = EVALS / "results" / name
        path.parent.mkdir(exist_ok=True)
        run = {}
        if path.exists():
            run = {row["q"]: row for row in map(json.loads, path.read_text().splitlines())}
        todo = [case for case in cases if case["q"] not in run]
        self.stdout.write(f"{len(cases) - len(todo)} saved, {len(todo)} to go")
        with path.open("a") as out:
            for index, case in enumerate(todo):
                if index:
                    time.sleep(delay)
                start = time.perf_counter()
                try:
                    row = {"q": case["q"], "got": llm.parse(case["q"], timeout=30)}
                except llm.RateLimited as error:
                    raise CommandError(
                        f"Groq rate limit after {index} calls. Progress is saved; "
                        f"run the same command again later.\n{error}"
                    ) from None
                except llm.BadAnswer as error:
                    # The model's own mistake, so it counts as wrong.
                    row = {"q": case["q"], "got": None, "error": str(error)}
                except llm.LLMUnavailable as error:
                    raise CommandError(f"Groq call failed: {error}") from None
                row["ms"] = (time.perf_counter() - start) * 1000
                run[case["q"]] = row
                out.write(json.dumps(row) + "\n")
                out.flush()
                self.stdout.write(f"  {index + 1}/{len(todo)} {case['q']}")
        return run

    def report(self, cases, run, parser, split, show_errors):
        exact, by_tag, by_field, errors = 0, defaultdict(list), defaultdict(int), []
        for case in cases:
            got = run[case["q"]]["got"]
            hits = {
                f: got is not None and same(case["want"].get(f), got.get(f)) for f in FIELDS
            }
            ok = all(hits.values())
            exact += ok
            by_tag[case["tag"]].append(ok)
            for field, hit in hits.items():
                by_field[field] += hit
            if not ok:
                errors.append((case["q"], case["want"], got))
        n = len(cases)
        times = [run[case["q"]]["ms"] for case in cases]
        summary = {
            "parser": parser if parser == "rules" else settings.GROQ_MODEL,
            "prompt": None if parser == "rules" else llm.prompt_version(),
            "split": split,
            "queries": n,
            "all_filters_correct_pct": round(100 * exact / n, 1),
            "field_accuracy_pct": {f: round(100 * by_field[f] / n, 1) for f in FIELDS},
            "correct_by_type": {t: f"{sum(v)}/{len(v)}" for t, v in sorted(by_tag.items())},
            "latency_ms": {
                "p50": round(percentile(times, 0.5), 2),
                "p95": round(percentile(times, 0.95), 2),
            },
        }
        (EVALS / "results").mkdir(exist_ok=True)
        out = EVALS / "results" / f"summary-{parser}-{split}.json"
        out.write_text(json.dumps(summary, indent=2) + "\n")
        self.stdout.write(json.dumps(summary, indent=2))
        if show_errors:
            for query, want, got in errors:
                self.stdout.write(f"\n{query}\n  want {want}\n  got  {got}")
