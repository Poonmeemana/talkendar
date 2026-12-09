"use client";

import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AppHeader } from "@/components/app-header";
import { QuickAdd } from "@/components/quick-add";
import { WeekStrip } from "@/components/week-strip";
import { Agenda } from "@/components/agenda";
import { ItemDialog } from "@/components/item-dialog";
import { Conversation, type Turn } from "@/components/assistant";
import { LogoutButtons } from "@/components/logout-buttons";
import { api } from "@/lib/api";
import { addDays, daysOf, formatDay, type Item } from "@/lib/calendar";
import { TZ, useAsk, useCalendars, useEvents, type Chip, type ChatTurn } from "@/hooks/calendar-data";
import { useToday } from "@/hooks/use-today";

const AHEAD_DAYS = 60;

export function Home() {
  const today = useToday();
  const qc = useQueryClient();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [open, setOpen] = useState<Item | null>(null);
  const askMutation = useAsk();
  const calendars = useCalendars();
  const upcoming = useEvents(today ?? "", today ? addDays(today, AHEAD_DAYS) : "", !!today);
  const titles = useMemo(() => [...new Set((upcoming.data ?? []).map((i) => i.title))], [upcoming.data]);

  function ask(question: string) {
    // History for the model: answered questions only (a failed question and its error are left out).
    const history: ChatTurn[] = [];
    turns.forEach((t, i) => {
      if (t.role === "assistant") history.push({ role: "user", text: (turns[i - 1] as { text: string }).text }, { role: "assistant", text: t.text });
    });
    setTurns((ts) => [...ts, { role: "user", text: question }]);
    askMutation.mutate([...history, { role: "user", text: question }], {
      onSuccess: (r) => setTurns((ts) => [...ts, { role: "assistant", text: r.reply, proposals: r.proposals, events: r.events }]),
      onError: (e) => setTurns((ts) => [...ts, { role: "error", text: e.message }]),
    });
  }

  async function openChip(chip: Chip) {
    if (!chip.date) return;
    const from = chip.date;
    const to = addDays(chip.date, 1);
    try {
      const items = await qc.fetchQuery({
        queryKey: ["events", from, to],
        queryFn: () => api<{ items: Item[] }>(`/api/events?from=${from}&to=${to}`).then((r) => r.items),
      });
      const item = items.find((i) => i.id === chip.id);
      if (item) setOpen(item);
      else toast(`“${chip.title}” is no longer on ${formatDay(chip.date)}.`);
    } catch (e) {
      toast.error(`Couldn't open it: ${(e as Error).message}`);
    }
  }

  return (
    <main className="mx-auto w-full max-w-[720px] px-5 pb-16 sm:px-6">
      <AppHeader link={{ href: "/month", label: "Month" }} />
      <div className="pt-8 sm:pt-12">
        <QuickAdd onAsk={ask} asking={askMutation.isPending} upcomingTitles={titles} />
      </div>
      <Conversation turns={turns} pending={askMutation.isPending} onOpen={openChip} onNew={() => setTurns([])} />
      {today && <Upcoming today={today} items={upcoming} onOpen={setOpen} />}
      <ItemDialog item={open} calendars={calendars.data ?? []} onClose={() => setOpen(null)} />
      <footer className="mt-20 border-t border-border pt-6 text-muted-foreground">
        <LogoutButtons />
      </footer>
    </main>
  );
}

function Upcoming({
  today,
  items: events,
  onOpen,
}: {
  today: string;
  items: ReturnType<typeof useEvents>;
  onOpen: (item: Item) => void;
}) {
  const [day, setDay] = useState<string | null>(null);
  const calendars = useCalendars();
  const items = useMemo(() => events.data ?? [], [events.data]);
  const busy = useMemo(() => new Set(items.flatMap((i) => daysOf(i, TZ))), [items]);

  return (
    <div className="mt-10">
      <WeekStrip today={today} selected={day} busy={busy} onSelect={setDay} />
      <div className="mt-12 flex items-baseline justify-between">
        <h2 className="text-[1.75rem] font-bold tracking-tight">{day ? formatDay(day) : "Upcoming"}</h2>
        {day && (
          <button type="button" onClick={() => setDay(null)} className="rounded text-sm text-primary underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring">
            Show all
          </button>
        )}
      </div>
      <div className="mt-3">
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
            onOpen={onOpen}
            empty={day ? `Nothing on ${formatDay(day)}.` : "Nothing in the next 60 days. Type something above to add it."}
          />
        )}
      </div>
    </div>
  );
}
