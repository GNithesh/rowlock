export type SeatStatus = "available" | "held" | "booked";

export type User = {
  id: number;
  name: string;
  email: string;
  role: "customer" | "organiser";
  can_check_in: boolean;
};

export type EventRow = {
  id: number;
  title: string;
  category: string;
  city: string;
  venue: string;
  starts_at: string;
  seats_left: number;
  from_price: number;
};

export type Section = { id: number; name: string; price: number; seats_left: number };

export type EventDetail = Omit<EventRow, "seats_left" | "from_price"> & {
  description: string;
  on_sale: boolean;
  max_seats: number;
  sections: Section[];
};

export type Seat = {
  id: number;
  section: number;
  row: string;
  number: number;
  status: SeatStatus;
};

export type Booking = {
  code: string;
  status: "pending" | "confirmed" | "expired" | "cancelled";
  total: number;
  from_waitlist: boolean;
  expires_at: string;
  server_time: string;
  event: Pick<EventRow, "id" | "title" | "city" | "venue" | "starts_at">;
  seats: {
    label: string;
    section: string;
    section_position: number;
    price: number;
    ticket_code: string | null;
    checked_in: boolean;
  }[];
};

export type WaitlistEntry = {
  id: number;
  status: "waiting" | "offered";
  section: string;
  section_id: number;
  event: { id: number; title: string };
  offer: string | null;
  ahead: number;
};

export type Dashboard = {
  id: number;
  title: string;
  city: string;
  venue: string;
  starts_at: string;
  revenue: number;
  checked_in: number;
  sections: {
    id: number;
    name: string;
    price: number;
    total: number;
    sold: number;
    held: number;
    waiting: number;
    revenue: number;
  }[];
  sales_by_day: { day: string; tickets: number }[];
  door_staff: { id: number; name: string; email: string }[];
};

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public data: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

function csrfToken() {
  return document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] ?? "";
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: {
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(method === "GET" ? {} : { "X-CSRFToken": csrfToken() }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "offline", "Can't reach the server. Check your connection and try again.");
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data?.code ?? "error",
      data?.message ?? "The server had a problem. Try again in a moment.",
      data ?? {},
    );
  }
  return data as T;
}

export const rupees = (n: number) => `₹${n.toLocaleString("en-IN")}`;

const zone = { timeZone: "Asia/Kolkata" } as const;
export const formatDate = (iso: string) =>
  new Date(iso).toLocaleDateString("en-IN", {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...zone,
  });
export const formatTime = (iso: string) =>
  new Date(iso)
    .toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", ...zone })
    .toLowerCase();
export const datePart = (iso: string, part: Intl.DateTimeFormatOptions) =>
  new Date(iso).toLocaleDateString("en-IN", { ...part, ...zone });
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
