"use client";

import { CloudOff, Lock, Repeat } from "lucide-react";
import { addDays, formatDay, formatTime, groupByDay, type Item } from "@/lib/calendar";
import { TZ, type Calendar } from "@/hooks/calendar-data";

export function dayLabel(day: string, today: string): string {
  if (day === today) return `Today, ${formatDay(day)}`;
  if (day === addDays(today, 1)) return `Tomorrow, ${formatDay(day)}`;
  return formatDay(day);
}

function timeLabel(item: Item): string {
  if (item.kind === "task") return item.due && item.due.length > 10 ? formatTime(item.due, TZ) : "Due";
  if (item.all_day) return "All day";
  return item.start ? formatTime(item.start, TZ) : "";
}

export function Agenda({
  items,
  today,
  only,
  calendars,
  onOpen,
  empty,
}: {
  items: Item[];
  today: string;
  only?: string | null;
  calendars: Calendar[];
  onOpen: (item: Item) => void;
  empty: React.ReactNode;
}) {
  const colors = new Map(calendars.map((c) => [c.id, c.color]));
  const groups = groupByDay(items, TZ, only ?? undefined).filter((g) => g.day >= today || only);
  if (groups.length === 0) return <p className="py-6 text-sm text-muted-foreground">{empty}</p>;
  return (
    <div className="space-y-6">
      {groups.map((g) => (
        <section key={g.day} aria-label={dayLabel(g.day, today)}>
          <h3 className="mb-3 text-lg font-medium">{dayLabel(g.day, today)}</h3>
          <ul className="space-y-2">
            {g.items.map((item) => (
              <li key={`${item.id}-${item.start ?? item.due}`}>
                <button
                  type="button"
                  onClick={() => onOpen(item)}
                  className="card flex w-full items-center gap-4 px-5 py-4 text-left transition-shadow hover:shadow-[0_2px_4px_rgb(15_23_42/0.05),0_8px_24px_rgb(15_23_42/0.08)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                >
                  <span
                    aria-hidden
                    className="h-7 w-1 shrink-0 rounded-full"
                    style={
                      item.kind === "task"
                        ? { boxShadow: "inset 0 0 0 1.5px var(--foreground)" }
                        : { background: (item.calendar_id && colors.get(item.calendar_id)) || "var(--primary)" }
                    }
                  />
                  <span className="tabular w-14 shrink-0 text-[1.05rem] text-muted-foreground">{timeLabel(item)}</span>
                  <span aria-hidden className="h-7 w-px shrink-0 bg-border" />
                  <span className="min-w-0 flex-1 truncate text-[1.05rem] font-medium">
                    {item.title}
                    {item.priority === "high" && <span className="ml-1.5 text-xs font-semibold text-clash">high</span>}
                  </span>
                  <span className="flex shrink-0 items-center gap-1.5 text-muted-foreground">
                    {item.recurring && <Repeat className="size-3.5" aria-label="Repeats" />}
                    {item.edit_blocked && <Lock className="size-3.5" aria-label="Edit on the iPhone" />}
                    {item.kind === "event" && item.synced === false && (
                      <CloudOff className="size-3.5 text-clash" aria-label="Not on the iPhone yet" />
                    )}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
