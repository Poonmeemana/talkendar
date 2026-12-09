"use client";

import Link from "next/link";
import { CalendarDays, ChevronDown, Plus, RefreshCw } from "lucide-react";
import { ApiError } from "@/lib/api";
import { useSync } from "@/hooks/calendar-data";

export function AppHeader({ link }: { link: { href: string; label: string } }) {
  const sync = useSync();
  let status = "Syncing…";
  if (sync.isError) status = sync.error instanceof ApiError && sync.error.status === 503 ? "iPhone sync off" : "Sync failed";
  else if (sync.data && !sync.isFetching) status = sync.data.errors.length ? "Synced with problems" : "Synced with iPhone";
  const LinkIcon = link.href === "/" ? Plus : CalendarDays;

  return (
    <header className="flex items-center justify-between gap-3 border-b border-border py-4 sm:py-5">
      <Link
        href="/"
        className="flex items-center gap-2 rounded-lg text-lg font-bold sm:gap-2.5 sm:text-xl tracking-tight focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
      >
        <CalendarDays className="size-6 text-primary sm:size-7" strokeWidth={2.25} aria-hidden />
        Talkendar
      </Link>
      <div className="flex items-center gap-1.5 sm:gap-3">
        <button
          type="button"
          onClick={() => sync.refetch()}
          title={sync.data ? `Last synced ${new Date(sync.data.at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}` : undefined}
          aria-label={status}
          className={`flex h-10 items-center gap-1.5 rounded-full px-1 text-xs hover:bg-card sm:gap-2 sm:px-2 sm:text-sm focus-visible:outline-2 focus-visible:outline-ring ${
            sync.isError ? "text-clash" : "text-muted-foreground"
          }`}
        >
          <RefreshCw className={`size-4 ${sync.isError ? "" : "text-primary"} ${sync.isFetching ? "animate-spin" : ""}`} aria-hidden />
          <span className="hidden whitespace-nowrap min-[430px]:inline">{status}</span>
        </button>
        <span aria-hidden className="h-6 w-px bg-border" />
        <Link
          href={link.href}
          className="flex h-10 items-center gap-1.5 rounded-full bg-card px-3 text-sm font-semibold sm:px-4 shadow-[var(--shadow-card)] hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        >
          <LinkIcon className="size-4" aria-hidden />
          {link.label}
          {link.href !== "/" && <ChevronDown className="size-3.5 text-muted-foreground" aria-hidden />}
        </Link>
      </div>
    </header>
  );
}
