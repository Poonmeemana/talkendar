"use client";

import { useMemo, useState } from "react";
import { AppHeader } from "@/components/app-header";
import { QuickAdd } from "@/components/quick-add";
import { WeekStrip } from "@/components/week-strip";
import { Agenda } from "@/components/agenda";
import { ItemDialog } from "@/components/item-dialog";
import { LogoutButtons } from "@/components/logout-buttons";
import { addDays, daysOf, formatDay, type Item } from "@/lib/calendar";
import { TZ, useCalendars, useEvents } from "@/hooks/calendar-data";
import { useToday } from "@/hooks/use-today";

const AHEAD_DAYS = 60;

export function Home() {
  const today = useToday();
  return (
    <main className="mx-auto w-full max-w-xl px-4 pb-16 sm:px-6">
      <AppHeader link={{ href: "/month", label: "Month" }} />
      <div className="pt-4 sm:pt-10">
        <QuickAdd />
      </div>
      {today && <Upcoming today={today} />}
      <footer className="mt-16 border-t border-border pt-4 text-muted-foreground">
        <LogoutButtons />
      </footer>
    </main>
  );
}

function Upcoming({ today }: { today: string }) {
  const [day, setDay] = useState<string | null>(null);
  const [open, setOpen] = useState<Item | null>(null);
  const events = useEvents(today, addDays(today, AHEAD_DAYS));
  const calendars = useCalendars();
  const items = useMemo(() => events.data ?? [], [events.data]);
  const busy = useMemo(() => new Set(items.flatMap((i) => daysOf(i, TZ))), [items]);

  return (
    <div className="mt-10">
      <WeekStrip today={today} selected={day} busy={busy} onSelect={setDay} />
      <div className="mt-6 flex items-baseline justify-between">
        <h2 className="text-xl font-bold tracking-tight">{day ? formatDay(day) : "Upcoming"}</h2>
        {day && (
          <button type="button" onClick={() => setDay(null)} className="text-sm underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring">
            Show all
          </button>
        )}
      </div>
      <div className="mt-2">
        {events.isPending ? (
          <p className="py-6 text-sm text-muted-foreground">Loading…</p>
        ) : events.isError ? (
          <p className="py-6 text-sm text-clash">Couldn’t load events: {events.error.message}</p>
        ) : (
          <Agenda
            items={items}
            today={today}
            only={day}
            calendars={calendars.data ?? []}
            onOpen={setOpen}
            empty={day ? `Nothing on ${formatDay(day)}.` : "Nothing in the next 60 days. Type something above to add it."}
          />
        )}
      </div>
      <ItemDialog item={open} calendars={calendars.data ?? []} onClose={() => setOpen(null)} />
    </div>
  );
}
