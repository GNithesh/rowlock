import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, rupees } from "../api";
import { Loading, Problem, usePageTitle } from "../ui";

/** Stands in for a real provider's payment page. */
export default function Gateway() {
  const ref = useParams().ref!;
  const client = useQueryClient();
  const navigate = useNavigate();
  usePageTitle("Test payment");
  const payment = useQuery({
    queryKey: ["gateway", ref],
    queryFn: () => api<{ amount: number; status: string; booking: string }>(`/gateway/${ref}`),
  });
  const finish = useMutation({
    mutationFn: (outcome: "succeeded" | "failed") =>
      api<{ result: string; booking: string }>(`/gateway/${ref}`, "POST", { outcome }),
    onSuccess: ({ result, booking }) => {
      client.invalidateQueries({ queryKey: ["booking", booking] });
      client.invalidateQueries({ queryKey: ["bookings"] });
      if (result === "confirmed") navigate("/bookings", { replace: true });
    },
  });
  if (payment.error) return <Problem error={payment.error} />;
  if (!payment.data) return <Loading />;

  const result = finish.data?.result;
  return (
    <div className="narrow gateway">
      <h1>Test payment</h1>
      <p>This page stands in for a payment provider. No card is needed and no money moves.</p>
      <p className="amount">{rupees(payment.data.amount)}</p>
      <Problem error={finish.error} />
      {result === "refunded" ? (
        <>
          <p className="problem">
            The payment arrived after your hold ended and the seats had gone, so it was refunded.
          </p>
          <Link className="button" to="/">
            See events
          </Link>
        </>
      ) : result === "failed" || payment.data.status !== "created" ? (
        <>
          <p className="problem">
            {result === "failed"
              ? "The payment failed. Your seats are still held."
              : "This payment is already finished."}
          </p>
          <Link className="button" to={`/checkout/${payment.data.booking}`}>
            Back to checkout
          </Link>
        </>
      ) : (
        <div className="actions">
          <button
            className="button"
            disabled={finish.isPending}
            onClick={() => finish.mutate("succeeded")}
          >
            Approve payment
          </button>
          <button
            className="button quiet"
            disabled={finish.isPending}
            onClick={() => finish.mutate("failed")}
          >
            Decline payment
          </button>
        </div>
      )}
    </div>
  );
}
