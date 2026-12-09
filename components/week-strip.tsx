"use client";

import { weekDays } from "@/lib/calendar";

export function WeekStrip({
  today,
  selected,
  busy,
  onSelect,
}: {
  today: string;
  selected: string | null;
  busy: Set<string>;
  onSelect: (day: string | null) => void;
}) {
  return (
    <div className="grid grid-cols-7 gap-1" role="group" aria-label="Next 7 days">
      {weekDays(today).map((day) => {
        const d = new Date(`${day}T12:00:00Z`);
        const name = d.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
        const on = selected === day;
        const label = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
        return (
          <button
            key={day}
            type="button"
            aria-pressed={on}
            aria-label={`${label}${busy.has(day) ? ", has events" : ""}`}
            onClick={() => onSelect(on ? null : day)}
            className={`flex flex-col items-center rounded-md py-2 transition-colors focus-visible:outline-2 focus-visible:outline-ring ${
              on ? "bg-foreground text-background" : "hover:bg-muted"
            }`}
          >
            <span className={`text-[0.7rem] ${on ? "" : "text-muted-foreground"}`}>{day === today ? "Today" : name}</span>
            <span className={`tabular text-lg leading-tight font-semibold ${day === today && !on ? "marker" : ""}`}>
              {d.getUTCDate()}
            </span>
            <span
              aria-hidden
              className={`mt-0.5 size-1.5 rounded-full ${busy.has(day) ? (on ? "bg-background" : "bg-foreground") : "bg-transparent"}`}
            />
          </button>
        );
      })}
    </div>
  );
}
