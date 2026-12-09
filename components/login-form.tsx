"use client";

import { useState } from "react";
import { safeNext } from "@/lib/auth";

export function LoginForm() {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ password }),
      });
      if (res.ok) {
        window.location.replace(safeNext(new URLSearchParams(window.location.search).get("next")));
        return;
      }
      if (res.status === 429) {
        const minutes = Math.ceil(Number(res.headers.get("retry-after") ?? 60) / 60);
        setError(`Too many wrong tries. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`);
      } else if (res.status === 503) {
        setError("Login is not set up on the server yet.");
      } else {
        setError("Wrong password.");
      }
    } catch {
      setError("Can't reach the server.");
    }
    setPassword("");
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="mt-7 flex flex-col gap-3">
      <input
        type="password"
        autoComplete="current-password"
        autoFocus
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        placeholder="Password"
        aria-label="Password"
        className="h-12 rounded-xl border border-border bg-background px-4 text-base placeholder:text-muted-foreground/70 focus:border-ring focus:ring-2 focus:ring-ring/30 focus:outline-none"
      />
      <button type="submit" disabled={busy} className="h-12 rounded-xl bg-primary px-4 text-base font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
        {busy ? "Checking…" : "Log in"}
      </button>
      {error && <p role="alert" className="text-sm font-medium text-clash">{error}</p>}
    </form>
  );
}
