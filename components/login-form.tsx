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
    <form onSubmit={submit} className="mt-6 flex flex-col gap-3">
      <input
        type="password"
        autoComplete="current-password"
        autoFocus
        required
        value={password}
        onChange={(e) => setPassword(e.target.value)}
        placeholder="Password"
        aria-label="Password"
        className="rounded-md border border-neutral-300 px-3 py-2"
      />
      <button type="submit" disabled={busy} className="rounded-md bg-neutral-900 px-3 py-2 text-white disabled:opacity-50">
        {busy ? "Checking…" : "Log in"}
      </button>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
    </form>
  );
}
