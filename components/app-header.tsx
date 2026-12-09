"use client";

import Link from "next/link";
import { RefreshCw } from "lucide-react";
import { ApiError } from "@/lib/api";
import { useSync } from "@/hooks/calendar-data";

export function AppHeader({ link }: { link: { href: string; label: string } }) {
  const sync = useSync();
  let status = "Syncing…";
  if (sync.isError) status = sync.error instanceof ApiError && sync.error.status === 503 ? "iPhone sync off" : "Sync failed";
  else if (sync.data && !sync.isFetching) status = sync.data.errors.length ? "Synced with problems" : "Synced with iPhone";

  return (
    <header className="flex items-center justify-between gap-3 py-4">
      <Link href="/" className="text-lg font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-ring">
        Talkendar
      </Link>
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => sync.refetch()}
          title={sync.data ? `Last synced ${new Date(sync.data.at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}` : undefined}
          className={`flex h-9 items-center gap-1.5 rounded-md px-2 text-xs hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring ${
            sync.isError ? "text-clash" : "text-muted-foreground"
          }`}
        >
          <RefreshCw className={`size-3.5 ${sync.isFetching ? "animate-spin" : ""}`} aria-hidden />
          {status}
        </button>
        <Link
          href={link.href}
          className="flex h-9 items-center rounded-md px-3 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
        >
          {link.label}
        </Link>
      </div>
    </header>
  );
}
