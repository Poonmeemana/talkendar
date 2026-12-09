"use client";

import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { AppHeader } from "@/components/app-header";
import { Agenda } from "@/components/agenda";
import { ItemDialog } from "@/components/item-dialog";
import { addDays, compareItems, daysOf, formatDay, monthGrid, type Item } from "@/lib/calendar";
import { TZ, useCalendars, useEvents } from "@/hooks/calendar-data";
import { useToday } from "@/hooks/use-today";

export function MonthView() {
  const today = useToday();
  return (
    <main className="mx-auto w-full max-w-[720px] px-5 pb-16 sm:px-6">
      <AppHeader link={{ href: "/", label: "Add" }} />
      {today && <Month today={today} />}
    </main>
  );
}

function Month({ today }: { today: string }) {
  const [ym, setYm] = useState(() => ({ y: Number(today.slice(0, 4)), m: Number(today.slice(5, 7)) }));
  const [day, setDay] = useState<string>(today);
  const [open, setOpen] = useState<Item | null>(null);
  const weeks = useMemo(() => monthGrid(ym.y, ym.m), [ym]);
  const first = weeks[0][0];
  const end = addDays(weeks.at(-1)!.at(-1)!, 1);
  const events = useEvents(first, end);
  const calendars = useCalendars();
  const colors = new Map((calendars.data ?? []).map((c) => [c.id, c.color]));
  const byDay = useMemo(() => {
    const map = new Map<string, Item[]>();
    for (const item of events.data ?? []) for (const d of daysOf(item, TZ)) map.set(d, [...(map.get(d) ?? []), item]);
    for (const list of map.values()) list.sort(compareItems);
    return map;
  }, [events.data]);
  const monthKey = `${ym.y}-${String(ym.m).padStart(2, "0")}`;
  const title = new Date(`${monthKey}-15T12:00:00Z`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });

  function shift(n: number) {
    const idx = ym.y * 12 + (ym.m - 1) + n;
    setYm({ y: Math.floor(idx / 12), m: (idx % 12) + 1 });
  }

  return (
    <div className="pt-8 sm:pt-10">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-[1.6rem] leading-tight font-bold tracking-tight min-[400px]:text-[1.75rem] sm:text-[2.5rem]">{title}</h1>
        <div className="flex items-center gap-2">
          <button type="button" aria-label="Previous month" onClick={() => shift(-1)} className="grid size-10 place-items-center rounded-full bg-card shadow-[var(--shadow-card)] hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring">
            <ChevronLeft className="size-5" />
          </button>
          <button
            type="button"
            onClick={() => {
              setYm({ y: Number(today.slice(0, 4)), m: Number(today.slice(5, 7)) });
              setDay(today);
            }}
            className="h-10 rounded-full bg-card px-4 text-sm font-semibold text-primary shadow-[var(--shadow-card)] hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
          >
            Today
          </button>
          <button type="button" aria-label="Next month" onClick={() => shift(1)} className="grid size-10 place-items-center rounded-full bg-card shadow-[var(--shadow-card)] hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring">
            <ChevronRight className="size-5" />
          </button>
        </div>
      </div>

      <div className="mt-6 grid grid-cols-7 text-center text-xs font-medium text-muted-foreground sm:text-sm" aria-hidden>
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => (
          <span key={d} className="pb-2">{d}</span>
        ))}
      </div>
      <div className="card grid grid-cols-7 gap-1 p-1.5 sm:p-2" role="grid" aria-label={title}>
        {weeks.flat().map((d) => {
          const list = byDay.get(d) ?? [];
          const inMonth = d.startsWith(monthKey);
          const on = d === day;
          return (
            <button
              key={d}
              type="button"
              onClick={() => setDay(d)}
              aria-pressed={on}
              aria-label={`${formatDay(d)}, ${list.length ? `${list.length} item${list.length > 1 ? "s" : ""}` : "nothing"}`}
              className={`flex min-h-12 flex-col items-stretch rounded-xl p-1 text-left transition-colors focus-visible:relative focus-visible:outline-2 focus-visible:outline-ring sm:min-h-24 sm:p-1.5 ${
                on ? "bg-foreground text-background" : d === today ? "bg-accent text-primary hover:bg-[#dde9ff]" : "hover:bg-muted"
              } ${inMonth || on ? "" : "text-muted-foreground/50"}`}
            >
              <span className="tabular self-start px-1 text-sm font-bold sm:text-base">
                {Number(d.slice(8))}
              </span>
              {/* phone: colored dots; wider screens: titles */}
              <span className="mt-1 flex flex-wrap gap-0.5 px-1 sm:hidden">
                {list.slice(0, 4).map((i) => (
                  <span key={`${i.id}-${i.start}`} className="size-1.5 rounded-full" style={{ background: (i.calendar_id && colors.get(i.calendar_id)) || "var(--primary)", boxShadow: on ? "0 0 0 1.5px white" : undefined }} />
                ))}
              </span>
              <span className="mt-0.5 hidden space-y-0.5 sm:block">
                {list.slice(0, 3).map((i) => (
                  <span key={`${i.id}-${i.start}`} className="flex items-center gap-1 truncate text-[0.7rem] leading-tight">
                    <span className="size-1.5 shrink-0 rounded-full" style={{ background: (i.calendar_id && colors.get(i.calendar_id)) || "var(--primary)" }} />
                    <span className="truncate">{i.title}</span>
                  </span>
                ))}
                {list.length > 3 && <span className="block text-[0.7rem] opacity-70">+{list.length - 3} more</span>}
              </span>
            </button>
          );
        })}
      </div>

      <div className="mt-10">
        <h2 className="mb-4 text-[1.75rem] font-bold tracking-tight">{formatDay(day)}</h2>
        <Agenda
          items={events.data ?? []}
          today={today}
          only={day}
          calendars={calendars.data ?? []}
          onOpen={setOpen}
          empty={`Nothing on ${formatDay(day)}. Go to Add to type something in.`}
        />
      </div>
      <ItemDialog item={open} calendars={calendars.data ?? []} onClose={() => setOpen(null)} />
    </div>
  );
}
