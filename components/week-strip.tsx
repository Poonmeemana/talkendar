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
    <div className="grid grid-cols-7 gap-1 sm:gap-2" role="group" aria-label="Next 7 days">
      {weekDays(today).map((day) => {
        const d = new Date(`${day}T12:00:00Z`);
        const name = d.toLocaleDateString("en-GB", { weekday: "short", timeZone: "UTC" });
        const on = selected === day;
        const isToday = day === today;
        const label = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
        const tile = on
          ? "bg-foreground text-background shadow-[var(--shadow-card)]"
          : isToday
            ? "bg-accent text-primary hover:bg-[#dde9ff]"
            : "bg-card/70 hover:bg-card hover:shadow-[var(--shadow-card)]";
        return (
          <button
            key={day}
            type="button"
            aria-pressed={on}
            aria-label={`${label}${busy.has(day) ? ", has events" : ""}`}
            onClick={() => onSelect(on ? null : day)}
            className={`flex flex-col items-center rounded-xl pt-3 pb-2.5 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring sm:rounded-2xl sm:pt-4 sm:pb-3 ${tile}`}
          >
            <span className={`text-[0.75rem] sm:text-sm ${on ? "" : isToday ? "font-semibold" : "text-muted-foreground"}`}>
              {isToday ? "Today" : name}
            </span>
            <span className="tabular mt-1 text-xl leading-tight font-bold sm:text-[1.6rem]">{d.getUTCDate()}</span>
            <span
              aria-hidden
              className={`mt-1.5 h-1.5 rounded-full ${
                isToday && !on ? "w-3 bg-primary" : busy.has(day) ? `w-1.5 ${on ? "bg-background" : "bg-foreground"}` : "w-1.5 bg-transparent"
              }`}
            />
          </button>
        );
      })}
    </div>
  );
}
