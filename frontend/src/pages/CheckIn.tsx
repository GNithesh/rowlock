import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { api, formatDate } from "../api";
import { Loading, Problem, usePageTitle } from "../ui";

type Detector = { detect(source: HTMLVideoElement): Promise<{ rawValue: string }[]> };
type DetectorClass = new (options: { formats: string[] }) => Detector;
const QRDetector = (window as unknown as { BarcodeDetector?: DetectorClass }).BarcodeDetector;

export default function CheckIn() {
  usePageTitle("Check tickets");
  const [eventId, setEventId] = useState("");
  const [code, setCode] = useState("");
  const [camera, setCamera] = useState(false);
  const events = useQuery({
    queryKey: ["door-events"],
    queryFn: () =>
      api<{ events: { id: number; title: string; starts_at: string }[] }>("/check-in"),
  });
  const list = events.data?.events ?? [];
  const selected = eventId || String(list[0]?.id ?? "");

  const check = useMutation({
    mutationFn: (ticket: string) =>
      api<{ name: string; seat: string; section: string }>("/check-in", "POST", {
        event_id: Number(selected),
        code: ticket,
      }),
    onSettled: () => setCode(""),
  });

  if (events.error) return <Problem error={events.error} />;
  if (!events.data) return <Loading />;
  if (!list.length) return <p className="note">You are not on the door team for any event.</p>;

  return (
    <div className="narrow">
      <h1>Check tickets</h1>
      <div className="form">
        <div>
          <label htmlFor="door-event">Event</label>
          <select
            id="door-event"
            value={selected}
            onChange={(e) => {
              setEventId(e.target.value);
              check.reset();
            }}
          >
            {list.map((e) => (
              <option key={e.id} value={e.id}>
                {e.title}, {formatDate(e.starts_at)}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="verdict" role="status" data-result={check.isSuccess ? "yes" : check.isError ? "no" : "idle"}>
        {check.isSuccess ? (
          <>
            <strong>Let them in</strong>
            <span>
              {check.data.name}, seat {check.data.seat}, {check.data.section}
            </span>
          </>
        ) : check.isError ? (
          <>
            <strong>Stop</strong>
            <span>{check.error.message}</span>
          </>
        ) : (
          <span>Scan a ticket or type its code.</span>
        )}
      </div>

      <form
        className="inline"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          check.mutate(code);
        }}
      >
        <label htmlFor="ticket">Ticket code</label>
        <input
          id="ticket"
          value={code}
          required
          autoComplete="off"
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          placeholder="ABCD-EFGH-JKLM"
        />
        <button className="button small" disabled={check.isPending}>
          Check ticket
        </button>
      </form>

      {QRDetector ? (
        <>
          <button className="button quiet small" onClick={() => setCamera(!camera)}>
            {camera ? "Turn camera off" : "Scan with camera"}
          </button>
          {camera && <Camera onCode={(value) => check.mutate(value)} />}
        </>
      ) : (
        <p className="fine">This browser can't scan QR codes. Use Chrome, or type the code.</p>
      )}
    </div>
  );
}

function Camera({ onCode }: { onCode: (code: string) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const report = useRef(onCode);
  report.current = onCode;
  const [error, setError] = useState<Error>();

  useEffect(() => {
    let stream: MediaStream | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    let last = "";
    const detector = new QRDetector!({ formats: ["qr_code"] });

    async function look() {
      if (stopped) return;
      const found = await detector.detect(video.current!).catch(() => []);
      const value = found[0]?.rawValue ?? "";
      // Report a ticket once per appearance, not on every frame.
      if (!stopped && value && value !== last) report.current(value);
      last = value;
      timer = setTimeout(look, 300);
    }
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        if (stopped) return stream.getTracks().forEach((t) => t.stop());
        video.current!.srcObject = stream;
        await video.current!.play();
        look();
      } catch {
        if (!stopped) setError(new Error("The camera is blocked. Allow it in your browser settings."));
      }
    })();
    return () => {
      stopped = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);
  return error ? <Problem error={error} /> : <video ref={video} className="camera" muted playsInline />;
}
