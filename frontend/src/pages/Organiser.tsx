import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  api,
  capital,
  type Dashboard as DashboardData,
  datePart,
  formatDate,
  formatTime,
  plural,
  rupees,
} from "../api";
import { Empty, Loading, Problem, usePageTitle } from "../ui";

type MyEvent = {
  id: number;
  title: string;
  city: string;
  starts_at: string;
  total: number;
  sold: number;
};

export function OrganiserHome() {
  usePageTitle("Your events");
  const events = useQuery({
    queryKey: ["my-events"],
    queryFn: () => api<{ events: MyEvent[] }>("/organiser/events"),
  });
  if (events.error) return <Problem error={events.error} />;
  if (!events.data) return <Loading />;
  if (!events.data.events.length) {
    return (
      <Empty to="/organiser/new" action="Create an event">
        You haven't created any events.
      </Empty>
    );
  }
  return (
    <>
      <div className="title-row">
        <h1>Your events</h1>
        <Link className="button" to="/organiser/new">
          Create an event
        </Link>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Event</th>
              <th>Date</th>
              <th>City</th>
              <th className="num">Sold</th>
            </tr>
          </thead>
          <tbody>
            {events.data.events.map((e) => (
              <tr key={e.id}>
                <td>
                  <Link to={`/organiser/${e.id}`}>{e.title}</Link>
                </td>
                <td>{formatDate(e.starts_at)}</td>
                <td>{e.city}</td>
                <td className="num">
                  {e.sold} of {e.total}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function Dashboard() {
  const id = useParams().id!;
  const query = useQuery({
    queryKey: ["dashboard", id],
    queryFn: () => api<DashboardData>(`/organiser/events/${id}`),
    refetchInterval: 10_000,
  });
  const data = query.data;
  usePageTitle(data?.title);
  if (query.error) return <Problem error={query.error} />;
  if (!data) return <Loading />;

  const sold = data.sections.reduce((n, s) => n + s.sold, 0);
  const total = data.sections.reduce((n, s) => n + s.total, 0);
  const peak = Math.max(1, ...data.sales_by_day.map((d) => d.tickets));
  return (
    <>
      <h1>{data.title}</h1>
      <p>
        {formatDate(data.starts_at)}, {formatTime(data.starts_at)} at {data.venue}, {data.city}.{" "}
        <Link to={`/events/${id}`}>See the seat map</Link>
      </p>
      <p className="headline">
        {rupees(data.revenue)} from {sold} of {total} seats. {data.checked_in} checked in.
      </p>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Section</th>
              <th className="num">Price</th>
              <th className="wide">Seats sold</th>
              <th className="num">Paying now</th>
              <th className="num">Waitlist</th>
              <th className="num">Revenue</th>
            </tr>
          </thead>
          <tbody>
            {data.sections.map((s, index) => (
              <tr key={s.id}>
                <td>{s.name}</td>
                <td className="num">{rupees(s.price)}</td>
                <td>
                  <div className="meter" data-section={index % 6}>
                    <i style={{ width: `${(100 * s.sold) / s.total}%` }} />
                  </div>
                  {s.sold} of {s.total}
                </td>
                <td className="num">{s.held}</td>
                <td className="num">{s.waiting}</td>
                <td className="num">{rupees(s.revenue)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h2>Tickets sold, last 14 days</h2>
      <ol className="days">
        {data.sales_by_day.map((d) => (
          <li key={d.day} title={`${d.day}: ${plural(d.tickets, "ticket")}`}>
            <span>{d.tickets || ""}</span>
            <i style={{ height: `${(100 * d.tickets) / peak}px` }} />
            <small>{datePart(`${d.day}T12:00:00+05:30`, { day: "numeric" })}</small>
          </li>
        ))}
      </ol>

      <DoorTeam id={id} staff={data.door_staff} />
    </>
  );
}

function DoorTeam({ id, staff }: { id: string; staff: DashboardData["door_staff"] }) {
  const client = useQueryClient();
  const [email, setEmail] = useState("");
  const change = useMutation({
    mutationFn: ({ method, email }: { method: "POST" | "DELETE"; email: string }) =>
      api(`/organiser/events/${id}/staff`, method, { email }),
    onSuccess: () => {
      setEmail("");
      client.invalidateQueries({ queryKey: ["dashboard", id] });
    },
  });
  return (
    <section>
      <h2>Door team</h2>
      <p>These people can check tickets for this event.</p>
      <ul className="lines">
        {staff.map((person) => (
          <li key={person.id}>
            <span>
              {person.name}, {person.email}
            </span>
            <button
              className="link"
              onClick={() => change.mutate({ method: "DELETE", email: person.email })}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form
        className="inline"
        onSubmit={(e) => {
          e.preventDefault();
          change.mutate({ method: "POST", email });
        }}
      >
        <label htmlFor="staff-email">Email</label>
        <input
          id="staff-email"
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <button className="button small">Add to door team</button>
      </form>
      <Problem error={change.error} />
    </section>
  );
}

const CATEGORIES = ["music", "comedy", "theatre", "dance", "sports", "workshop"];
let nextKey = 0;
const newSection = () => ({
  key: `section-${nextKey++}`,
  name: "",
  price: "500",
  rows: "5",
  seats_per_row: "12",
});

export function NewEvent() {
  usePageTitle("Create an event");
  const navigate = useNavigate();
  const client = useQueryClient();
  const [form, setForm] = useState({
    title: "",
    description: "",
    category: "music",
    city: "",
    venue: "",
    starts_at: "",
  });
  const [sections, setSections] = useState(() => [{ ...newSection(), name: "Stalls" }]);

  const create = useMutation({
    mutationFn: () =>
      api<{ id: number }>("/organiser/events", "POST", {
        ...form,
        starts_at: `${form.starts_at}:00+05:30`,
        sections: sections.map(({ name, price, rows, seats_per_row }) => ({
          name,
          price: Number(price),
          rows: Number(rows),
          seats_per_row: Number(seats_per_row),
        })),
      }),
    onSuccess: ({ id }) => {
      client.invalidateQueries({ queryKey: ["my-events"] });
      navigate(`/organiser/${id}`);
    },
  });

  const field = (name: keyof typeof form) => ({
    id: name,
    value: form[name],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value }),
  });
  const update = (key: string, change: object) =>
    setSections(sections.map((s) => (s.key === key ? { ...s, ...change } : s)));
  const seats = sections.reduce((n, s) => n + Number(s.rows) * Number(s.seats_per_row), 0);

  return (
    <div className="narrow">
      <h1>Create an event</h1>
      <form
        className="form"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <div>
          <label htmlFor="title">Title</label>
          <input {...field("title")} required maxLength={140} />
        </div>
        <div>
          <label htmlFor="description">Description</label>
          <textarea {...field("description")} rows={3} maxLength={4000} />
        </div>
        <div className="pair">
          <div>
            <label htmlFor="category">Category</label>
            <select {...field("category")}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {capital(c)}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="starts_at">Date and time (IST)</label>
            <input {...field("starts_at")} type="datetime-local" required />
          </div>
        </div>
        <div className="pair">
          <div>
            <label htmlFor="venue">Venue</label>
            <input {...field("venue")} required maxLength={140} />
          </div>
          <div>
            <label htmlFor="city">City</label>
            <input {...field("city")} required maxLength={60} />
          </div>
        </div>
        <h2>Seating, from the stage back</h2>
        {sections.map((s) => (
          <fieldset key={s.key} className="section-edit">
            <legend>{s.name || "New section"}</legend>
            {(
              [
                ["name", "Name", "text", undefined],
                ["price", "Price ₹", "number", 200000],
                ["rows", "Rows", "number", 30],
                ["seats_per_row", "Seats per row", "number", 30],
              ] as const
            ).map(([name, label, type, max]) => (
              <div key={name}>
                <label htmlFor={`${s.key}-${name}`}>{label}</label>
                <input
                  id={`${s.key}-${name}`}
                  type={type}
                  min={type === "number" ? 1 : undefined}
                  max={max}
                  maxLength={40}
                  required
                  value={s[name]}
                  onChange={(e) => update(s.key, { [name]: e.target.value })}
                />
              </div>
            ))}
            {sections.length > 1 && (
              <button
                type="button"
                className="link"
                onClick={() => setSections(sections.filter((x) => x.key !== s.key))}
              >
                Remove section
              </button>
            )}
          </fieldset>
        ))}
        {sections.length < 6 && (
          <button
            type="button"
            className="button quiet small"
            onClick={() => setSections([...sections, newSection()])}
          >
            Add a section
          </button>
        )}
        <Problem error={create.error} />
        <button className="button" disabled={create.isPending}>
          Create event with {plural(seats, "seat")}
        </button>
      </form>
    </div>
  );
}
