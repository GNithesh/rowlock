import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  api,
  ApiError,
  type EventDetail,
  formatDate,
  formatTime,
  plural,
  rupees,
  type Seat,
  type SeatStatus,
} from "../api";
import { Loading, Problem, usePageTitle, useUser } from "../ui";

/** Keeps the seat map current. Returns true while the live connection is up. */
function useLiveSeats(eventId: string) {
  const client = useQueryClient();
  const [live, setLive] = useState(false);
  useEffect(() => {
    let socket: WebSocket;
    let timer: ReturnType<typeof setTimeout>;
    let attempts = 0;
    let closed = false;
    const key = ["seats", eventId];

    function connect() {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}/ws/events/${eventId}/`);
      socket.onopen = () => {
        attempts = 0;
        setLive(true);
        // Catch up on anything that changed while we were not connected.
        client.invalidateQueries({ queryKey: key });
      };
      socket.onmessage = (message) => {
        const changes = new Map<number, SeatStatus>(
          JSON.parse(message.data).seats.map((s: Seat) => [s.id, s.status]),
        );
        client.setQueryData<{ seats: Seat[] }>(key, (old) =>
          old && {
            seats: old.seats.map((seat) =>
              changes.has(seat.id) ? { ...seat, status: changes.get(seat.id)! } : seat,
            ),
          },
        );
      };
      socket.onclose = () => {
        setLive(false);
        if (!closed) timer = setTimeout(connect, Math.min(1000 * 2 ** attempts++, 15_000));
      };
    }
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket.close();
    };
  }, [client, eventId]);
  return live;
}

export default function EventPage() {
  const id = useParams().id!;
  const { user } = useUser();
  const navigate = useNavigate();
  const client = useQueryClient();
  const [picked, setPicked] = useState<number[]>([]);
  const live = useLiveSeats(id);

  const event = useQuery({
    queryKey: ["event", id],
    queryFn: () => api<EventDetail>(`/events/${id}`),
  });
  const seats = useQuery({
    queryKey: ["seats", id],
    queryFn: () => api<{ seats: Seat[] }>(`/events/${id}/seats`),
    refetchInterval: 30_000,
  });
  usePageTitle(event.data?.title);

  const byId = useMemo(() => new Map(seats.data?.seats.map((s) => [s.id, s])), [seats.data]);
  const chosen = picked.map((p) => byId.get(p)).filter((s): s is Seat => !!s);
  const lost = chosen.filter((s) => s.status !== "available");
  const keep = chosen.filter((s) => s.status === "available");

  const hold = useMutation({
    mutationFn: () =>
      api<{ code: string }>("/bookings", "POST", {
        event_id: Number(id),
        seat_ids: keep.map((s) => s.id),
      }),
    onSuccess: ({ code }) => navigate(`/checkout/${code}`),
    onError: () => client.invalidateQueries({ queryKey: ["seats", id] }),
  });
  const join = useMutation({
    mutationFn: (section_id: number) => api("/waitlist", "POST", { section_id }),
  });

  if (event.error) return <Problem error={event.error} />;
  if (!event.data || !seats.data) return seats.error ? <Problem error={seats.error} /> : <Loading />;

  const { sections, max_seats: maxSeats } = event.data;
  const price = new Map(sections.map((s) => [s.id, s.price]));
  const total = keep.reduce((sum, seat) => sum + price.get(seat.section)!, 0);
  const activeHold =
    hold.error instanceof ApiError && hold.error.code === "active_hold"
      ? String(hold.error.data.booking)
      : null;

  function toggle(seat: Seat) {
    hold.reset();
    setPicked((now) => {
      const open = now.filter((p) => byId.get(p)?.status === "available");
      if (open.includes(seat.id)) return open.filter((p) => p !== seat.id);
      return open.length < maxSeats ? [...open, seat.id] : open;
    });
  }

  return (
    <>
      <header className="event-head">
        <h1>{event.data.title}</h1>
        <p className="event-when">
          {formatDate(event.data.starts_at)}, {formatTime(event.data.starts_at)} at{" "}
          {event.data.venue}, {event.data.city}
        </p>
        {event.data.description && <p className="event-about">{event.data.description}</p>}
      </header>

      <div className="booking">
        <section className="map" aria-label="Seat map">
          <div className="map-scroll">
            <div className="stage">Stage</div>
            {sections.map((section, index) => {
              const rows = Map.groupBy(
                seats.data.seats.filter((s) => s.section === section.id),
                (s) => s.row,
              );
              const left = [...rows.values()].flat().filter((s) => s.status === "available").length;
              return (
                <fieldset key={section.id} className="section" data-section={index % 6}>
                  <legend>
                    {section.name}, {rupees(section.price)}{" "}
                    <span>{left ? `${left} left` : "none left"}</span>
                  </legend>
                  {[...rows].map(([row, rowSeats]) => (
                    <div className="row" key={row}>
                      <span aria-hidden>{row}</span>
                      {rowSeats.map((seat) => {
                        const isPicked = picked.includes(seat.id) && seat.status === "available";
                        return (
                          <button
                            key={seat.id}
                            className="seat"
                            data-status={isPicked ? "picked" : seat.status}
                            aria-pressed={isPicked}
                            aria-label={`${seat.row}${seat.number}, ${section.name}, ${seat.status}`}
                            disabled={seat.status !== "available" || !event.data.on_sale}
                            onClick={() => toggle(seat)}
                          >
                            {seat.number}
                          </button>
                        );
                      })}
                      <span aria-hidden>{row}</span>
                    </div>
                  ))}
                  {left === 0 && event.data.on_sale && (
                    <div className="waitlist">
                      {join.isSuccess && join.variables === section.id ? (
                        <p role="status">
                          You're on the list. We'll hold a seat for 15 minutes if one opens up. See{" "}
                          <Link to="/bookings">My bookings</Link>.
                        </p>
                      ) : user ? (
                        <button className="button small" onClick={() => join.mutate(section.id)}>
                          Join the waitlist for {section.name}
                        </button>
                      ) : (
                        <p>
                          <Link to="/login" state={{ from: `/events/${id}` }}>
                            Log in
                          </Link>{" "}
                          to join the waitlist.
                        </p>
                      )}
                      {join.variables === section.id && <Problem error={join.error} />}
                    </div>
                  )}
                </fieldset>
              );
            })}
          </div>
          <ul className="key">
            <li>
              <i className="seat" data-status="available" /> Available
            </li>
            <li>
              <i className="seat" data-status="held" /> Someone is paying
            </li>
            <li>
              <i className="seat" data-status="booked" /> Booked
            </li>
            <li className="live" data-on={live}>
              {live ? "Updating live" : "Reconnecting…"}
            </li>
          </ul>
        </section>

        <aside className="summary" aria-live="polite">
          <h2>{keep.length ? plural(keep.length, "seat") : "Pick your seats"}</h2>
          {keep.length === 0 && <p>Up to {maxSeats} per person for this event.</p>}
          {keep.length > 0 && (
            <ul>
              {keep.map((seat) => (
                <li key={seat.id}>
                  <span>
                    {seat.row}
                    {seat.number}, {sections.find((s) => s.id === seat.section)!.name}
                  </span>
                  <span>{rupees(price.get(seat.section)!)}</span>
                </li>
              ))}
              <li className="total">
                <span>Total</span>
                <span>{rupees(total)}</span>
              </li>
            </ul>
          )}
          {lost.length > 0 && !hold.isPending && !hold.isSuccess && (
            <p className="problem">
              {lost.map((s) => `${s.row}${s.number}`).join(", ")} just went to someone else.
            </p>
          )}
          {!event.data.on_sale ? (
            <p>Booking has closed.</p>
          ) : user ? (
            <button
              className="button"
              disabled={!keep.length || hold.isPending}
              onClick={() => hold.mutate()}
            >
              {hold.isPending ? "Holding…" : "Hold and pay"}
            </button>
          ) : (
            <Link className="button" to="/login" state={{ from: `/events/${id}` }}>
              Log in to book
            </Link>
          )}
          <Problem error={hold.error} />
          {activeHold && <Link to={`/checkout/${activeHold}`}>Go to those seats</Link>}
          <p className="fine">Seats are held for 5 minutes while you pay.</p>
        </aside>
      </div>
    </>
  );
}
