import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useState } from "react";
import { Link } from "react-router-dom";

import {
  api,
  type Booking,
  formatDate,
  formatTime,
  plural,
  rupees,
  type WaitlistEntry,
} from "../api";
import { clock, Empty, Loading, Problem, usePageTitle, useSecondsLeft } from "../ui";

export default function MyBookings() {
  usePageTitle("My bookings");
  const bookings = useQuery({
    queryKey: ["bookings"],
    queryFn: () => api<{ bookings: Booking[] }>("/bookings"),
    refetchInterval: 15_000,
  });
  const waitlist = useQuery({
    queryKey: ["waitlist"],
    queryFn: () => api<{ entries: WaitlistEntry[] }>("/waitlist"),
    refetchInterval: 15_000,
  });
  if (bookings.error) return <Problem error={bookings.error} />;
  if (!bookings.data) return <Loading />;

  const all = bookings.data.bookings;
  const pending = all.filter((b) => b.status === "pending");
  const confirmed = all.filter((b) => b.status === "confirmed");
  const cancelled = all.filter((b) => b.status === "cancelled");
  const waiting = waitlist.data?.entries.filter((e) => e.status === "waiting") ?? [];

  if (!all.length && !waiting.length) {
    return (
      <Empty to="/" action="See events">
        You have no bookings yet.
      </Empty>
    );
  }
  return (
    <>
      <h1>My bookings</h1>
      <Problem error={waitlist.error} />
      {pending.map((booking) => (
        <Pending key={booking.code} booking={booking} />
      ))}
      {confirmed.map((booking) => (
        <Confirmed key={booking.code} booking={booking} />
      ))}
      {waiting.length > 0 && (
        <section>
          <h2>Waitlists</h2>
          <ul className="lines">
            {waiting.map((entry) => (
              <Waiting key={entry.id} entry={entry} />
            ))}
          </ul>
        </section>
      )}
      {cancelled.length > 0 && (
        <section>
          <h2>Cancelled</h2>
          <ul className="lines">
            {cancelled.map((b) => (
              <li key={b.code}>
                <span>
                  {b.event.title}, {plural(b.seats.length, "seat")}
                </span>
                <span>{rupees(b.total)} refunded</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

function Pending({ booking }: { booking: Booking }) {
  const left = useSecondsLeft(booking);
  if (!left) return null;
  return (
    <div className="pending">
      <p>
        <strong>
          {booking.from_waitlist ? "A seat opened up for " : "Waiting for payment: "}
          {booking.event.title}
        </strong>
        <br />
        {booking.seats.map((s) => s.label).join(", ")}, held for another {clock(left)}
      </p>
      <Link className="button" to={`/checkout/${booking.code}`}>
        Pay {rupees(booking.total)}
      </Link>
    </div>
  );
}

function Confirmed({ booking }: { booking: Booking }) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const cancel = useMutation({
    mutationFn: () => api(`/bookings/${booking.code}/cancel`, "POST"),
    onSuccess: () => client.invalidateQueries({ queryKey: ["bookings"] }),
  });
  const { event } = booking;
  return (
    <section className="booked">
      <h2>
        <Link to={`/events/${event.id}`}>{event.title}</Link>
      </h2>
      <p>
        {formatDate(event.starts_at)}, {formatTime(event.starts_at)} at {event.venue}, {event.city}
      </p>
      <ul className="tickets">
        {booking.seats.map((seat) => (
          <li key={seat.label} className="ticket" data-section={seat.section_position % 6}>
            <div className="ticket-seat">
              <strong>{seat.label}</strong>
              <span>{seat.section}</span>
              <span>{seat.checked_in ? "Used" : rupees(seat.price)}</span>
            </div>
            <div className="ticket-code">
              <QRCodeSVG
                value={seat.ticket_code!}
                size={104}
                marginSize={2}
                title={`Ticket ${seat.ticket_code}`}
              />
              <code>{seat.ticket_code!.match(/.{4}/g)!.join("-")}</code>
            </div>
          </li>
        ))}
      </ul>
      <Problem error={cancel.error} />
      {asking ? (
        <div className="actions">
          <button
            className="button danger small"
            disabled={cancel.isPending}
            onClick={() => cancel.mutate()}
          >
            Cancel booking and refund {rupees(booking.total)}
          </button>
          <button className="button quiet small" onClick={() => setAsking(false)}>
            Keep booking
          </button>
        </div>
      ) : (
        <button className="link" onClick={() => setAsking(true)}>
          Cancel booking
        </button>
      )}
    </section>
  );
}

function Waiting({ entry }: { entry: WaitlistEntry }) {
  const client = useQueryClient();
  const leave = useMutation({
    mutationFn: () => api(`/waitlist/${entry.id}`, "DELETE"),
    onSettled: () => client.invalidateQueries({ queryKey: ["waitlist"] }),
  });
  return (
    <li>
      <span>
        <Link to={`/events/${entry.event.id}`}>{entry.event.title}</Link>, {entry.section}.{" "}
        {entry.ahead ? `${entry.ahead} ahead of you` : "You're next"}
      </span>
      <button className="link" disabled={leave.isPending} onClick={() => leave.mutate()}>
        Leave waitlist
      </button>
    </li>
  );
}
