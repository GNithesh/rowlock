import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, capital, datePart, type EventRow, formatTime, plural, rupees } from "../api";
import { Loading, Problem, usePageTitle } from "../ui";

const FIELDS = ["category", "city", "when", "max_price", "keyword"] as const;
type Field = (typeof FIELDS)[number];

const WHEN: Record<string, string> = {
  today: "Today",
  tomorrow: "Tomorrow",
  this_weekend: "This weekend",
  this_week: "This week",
  next_week: "Next week",
  this_month: "This month",
};

export default function Home() {
  usePageTitle();
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");

  const active = FIELDS.filter((field) => params.get(field));
  const filterQuery = new URLSearchParams(active.map((f) => [f, params.get(f)!])).toString();

  const events = useQuery({
    queryKey: ["events", filterQuery],
    queryFn: () => api<{ events: EventRow[] }>(`/events?${filterQuery}`),
    placeholderData: keepPreviousData,
  });
  const options = useQuery({
    queryKey: ["options"],
    queryFn: () => api<{ cities: string[]; categories: string[] }>("/events/options"),
    staleTime: 300_000,
  });

  const search = useMutation({
    mutationFn: (query: string) =>
      api<{ filters: Partial<Record<Field, string | number>>; parsed_by: "ai" | "rules" }>(
        "/search",
        "POST",
        { query },
      ),
    onSuccess: ({ filters }, query) => {
      const next = new URLSearchParams({ q: query });
      for (const [field, value] of Object.entries(filters)) next.set(field, String(value));
      setParams(next);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (text.trim()) search.mutate(text.trim());
    else setParams({});
  }

  function setFilter(field: Field, value: string) {
    const next = new URLSearchParams(params);
    next.delete("q");
    if (value) next.set(field, value);
    else next.delete(field);
    setParams(next, { replace: true });
  }

  const rows = events.data?.events ?? [];
  const cities = options.data?.cities ?? [];
  const city = params.get("city") ?? "";

  return (
    <>
      <form className="search-ticket" onSubmit={submit} role="search">
        <div className="search-main">
          <label htmlFor="q">What do you want to see?</label>
          <input
            id="q"
            value={text}
            maxLength={200}
            onChange={(e) => setText(e.target.value)}
            placeholder="comedy in Chennai this week under 800"
            autoComplete="off"
          />
        </div>
        <button disabled={search.isPending}>{search.isPending ? "Reading…" : "Search"}</button>
      </form>
      <Problem error={search.error} />

      <div className="filters">
        <select
          aria-label="Category"
          value={params.get("category") ?? ""}
          onChange={(e) => setFilter("category", e.target.value)}
        >
          <option value="">Any kind</option>
          {options.data?.categories.map((c) => (
            <option key={c} value={c}>
              {capital(c)}
            </option>
          ))}
        </select>
        <select aria-label="City" value={city} onChange={(e) => setFilter("city", e.target.value)}>
          <option value="">Any city</option>
          {(city && !cities.includes(city) ? [city, ...cities] : cities).map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
        <select
          aria-label="Date"
          value={params.get("when") ?? ""}
          onChange={(e) => setFilter("when", e.target.value)}
        >
          <option value="">Any date</option>
          {Object.entries(WHEN).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
        <input
          aria-label="Highest price in rupees"
          type="number"
          min="0"
          step="50"
          placeholder="Max price ₹"
          value={params.get("max_price") ?? ""}
          onChange={(e) => setFilter("max_price", e.target.value)}
        />
        {params.get("keyword") && (
          <button className="chip" onClick={() => setFilter("keyword", "")}>
            “{params.get("keyword")}” <span aria-label="Remove">×</span>
          </button>
        )}
        {active.length > 0 && (
          <button
            className="link"
            onClick={() => {
              setText("");
              setParams({});
            }}
          >
            Clear filters
          </button>
        )}
      </div>

      <Problem error={events.error} />
      {events.isPending ? (
        <Loading />
      ) : (
        <>
          <h1 className="count" aria-live="polite">
            {plural(rows.length, "event")}
          </h1>
          {rows.length === 0 && !events.error && (
            <p className="note">Nothing matches all of these filters. Remove one to see more.</p>
          )}
          <ul className="strips">
            {rows.map((event) => (
              <li key={event.id}>
                <Link className="strip" to={`/events/${event.id}`} data-stock={event.category}>
                  <time className="stub" dateTime={event.starts_at}>
                    <span>{datePart(event.starts_at, { weekday: "short" })}</span>
                    <strong>{datePart(event.starts_at, { day: "numeric" })}</strong>
                    <span>{datePart(event.starts_at, { month: "short" })}</span>
                  </time>
                  <div className="strip-body">
                    <h2>{event.title}</h2>
                    <p>
                      {event.venue}, {event.city}
                    </p>
                    <p>
                      {capital(event.category)}, {formatTime(event.starts_at)}
                    </p>
                  </div>
                  <div className="strip-price">
                    {event.seats_left > 0 ? (
                      <>
                        <strong>from {rupees(event.from_price)}</strong>
                        <span className={event.seats_left <= 20 ? "few" : ""}>
                          {plural(event.seats_left, "seat")} left
                        </span>
                      </>
                    ) : (
                      <>
                        <strong>Sold out</strong>
                        <span>Join the waitlist</span>
                      </>
                    )}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
