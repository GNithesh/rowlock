import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { api, type User } from "../api";
import { Problem, usePageTitle } from "../ui";

const DEMO = [
  ["customer@demo.in", "Customer"],
  ["organiser@demo.in", "Organiser"],
  ["door@demo.in", "Door staff"],
];
const SHOW_DEMO = import.meta.env.VITE_DEMO !== "0";

export default function Auth({ mode }: { mode: "login" | "register" }) {
  const isNew = mode === "register";
  usePageTitle(isNew ? "Sign up" : "Log in");
  const client = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [form, setForm] = useState({ name: "", email: "", password: "", role: "customer" });

  const submit = useMutation({
    mutationFn: (body: Partial<typeof form>) =>
      api<{ user: User }>(`/auth/${mode}`, "POST", body),
    onSuccess: (data) => {
      client.clear();
      client.setQueryData(["me"], data);
      navigate(location.state?.from ?? "/", { replace: true });
    },
  });
  const field = (name: keyof typeof form) => ({
    id: name,
    value: form[name],
    required: true,
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value }),
  });

  return (
    <div className="narrow">
      <h1>{isNew ? "Sign up" : "Log in"}</h1>
      <form
        className="form"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          submit.mutate(form);
        }}
      >
        {isNew && (
          <div>
            <label htmlFor="name">Name</label>
            <input {...field("name")} autoComplete="name" />
          </div>
        )}
        <div>
          <label htmlFor="email">Email</label>
          <input {...field("email")} type="email" autoComplete="email" />
        </div>
        <div>
          <label htmlFor="password">Password</label>
          <input
            {...field("password")}
            type="password"
            minLength={isNew ? 8 : undefined}
            autoComplete={isNew ? "new-password" : "current-password"}
          />
          {isNew && <small>At least 8 characters.</small>}
        </div>
        {isNew && (
          <div>
            <label htmlFor="role">I want to</label>
            <select {...field("role")}>
              <option value="customer">Book tickets</option>
              <option value="organiser">Organise events</option>
            </select>
          </div>
        )}
        <Problem error={submit.error} />
        <button className="button" disabled={submit.isPending}>
          {isNew ? "Sign up" : "Log in"}
        </button>
      </form>
      <p>
        {isNew ? "Already have an account? " : "New here? "}
        <Link to={isNew ? "/login" : "/register"} state={location.state}>
          {isNew ? "Log in" : "Sign up"}
        </Link>
      </p>
      {!isNew && SHOW_DEMO && (
        <section className="demo">
          <h2>Try a demo account</h2>
          <div className="actions">
            {DEMO.map(([email, label]) => (
              <button
                key={email}
                className="button quiet small"
                onClick={() => submit.mutate({ email, password: "rowlock-demo" })}
              >
                {label}
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
