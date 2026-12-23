import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";

import { api, type Booking, formatDate, formatTime, plural, rupees } from "../api";
import { clock, Loading, Problem, usePageTitle, useSecondsLeft } from "../ui";

export default function Checkout() {
  const code = useParams().code!;
  const navigate = useNavigate();
  usePageTitle("Pay for your seats");
  const booking = useQuery({
    queryKey: ["booking", code],
    queryFn: () => api<Booking>(`/bookings/${code}`),
    staleTime: 0,
  });
  const left = useSecondsLeft(booking.data);
  const pay = useMutation({
    mutationFn: () => api<{ ref: string }>(`/bookings/${code}/pay`, "POST"),
    onSuccess: ({ ref }) => navigate(`/pay/${ref}`),
  });
  const release = useMutation({
    mutationFn: () => api(`/bookings/${code}/release`, "POST"),
    onSuccess: () => navigate(`/events/${booking.data!.event.id}`),
  });

  if (booking.error) return <Problem error={booking.error} />;
  if (!booking.data) return <Loading />;
  const { event, seats, status, total, from_waitlist } = booking.data;
  if (status === "confirmed") return <Navigate to="/bookings" replace />;

  if (status !== "pending" || left === 0) {
    return (
      <div className="narrow">
        <h1>Your hold has ended</h1>
        <p>The seats went back on sale. You haven't been charged.</p>
        <Link className="button" to={`/events/${event.id}`}>
          Choose seats again
        </Link>
      </div>
    );
  }
  return (
    <div className="narrow">
      <p className="timer" data-low={left < 60} role="timer">
        <strong>{clock(left)}</strong> left to pay
      </p>
      <h1>{event.title}</h1>
      <p>
        {formatDate(event.starts_at)}, {formatTime(event.starts_at)} at {event.venue}, {event.city}
      </p>
      {from_waitlist && <p>This seat opened up from the waitlist and is yours until the timer ends.</p>}
      <ul className="lines">
        {seats.map((seat) => (
          <li key={seat.label}>
            <span>
              {seat.label}, {seat.section}
            </span>
            <span>{rupees(seat.price)}</span>
          </li>
        ))}
        <li className="total">
          <span>{plural(seats.length, "seat")}</span>
          <span>{rupees(total)}</span>
        </li>
      </ul>
      <Problem error={pay.error ?? release.error} />
      <div className="actions">
        <button className="button" disabled={pay.isPending} onClick={() => pay.mutate()}>
          Pay {rupees(total)}
        </button>
        <button
          className="button quiet"
          disabled={release.isPending}
          onClick={() => release.mutate()}
        >
          Release seats
        </button>
      </div>
    </div>
  );
}
