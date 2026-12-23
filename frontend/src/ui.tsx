import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";

import { api, type Booking, type User } from "./api";

export function useUser() {
  const query = useQuery({
    queryKey: ["me"],
    queryFn: () => api<{ user: User | null }>("/auth/me"),
    staleTime: 60_000,
  });
  return { user: query.data?.user ?? null, loading: query.isPending };
}

export function Private({ children }: { children: ReactNode }) {
  const { user, loading } = useUser();
  const { pathname } = useLocation();
  if (loading) return <Loading />;
  if (!user) return <Navigate to="/login" state={{ from: pathname }} replace />;
  return children;
}

export function Loading() {
  return (
    <p className="note" role="status">
      Loading…
    </p>
  );
}

export function Problem({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p className="problem" role="alert">
      {error instanceof Error ? error.message : "Something went wrong. Try again."}
    </p>
  );
}

export function Empty({ children, to, action }: { children: ReactNode; to: string; action: string }) {
  return (
    <div className="empty">
      <p>{children}</p>
      <Link className="button" to={to}>
        {action}
      </Link>
    </div>
  );
}

export function usePageTitle(title?: string) {
  useEffect(() => {
    document.title = title ? `${title} | Rowlock` : "Rowlock";
  }, [title]);
}

/** Seconds left on a hold, measured against the server's clock, not this device's. */
export function useSecondsLeft(booking?: Booking) {
  const [now, setNow] = useState(Date.now);
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    if (booking) setOffset(Date.parse(booking.server_time) - Date.now());
  }, [booking]);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, []);
  if (!booking) return 0;
  return Math.max(0, Math.ceil((Date.parse(booking.expires_at) - now - offset) / 1000));
}

export const clock = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
