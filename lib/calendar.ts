// Date helpers for the calendar UI. Days are local "YYYY-MM-DD" strings in the calendar's timezone.

export type Item = {
  id: string;
  kind: "event" | "task";
  title: string;
  all_day: boolean;
  start: string | null; // UTC ISO for timed, "YYYY-MM-DD" for all-day
  end: string | null; // exclusive
  due: string | null; // "YYYY-MM-DD" or UTC ISO
  calendar_id: string | null;
  priority?: "high" | "medium" | "low" | null;
  recurring?: boolean;
  synced?: boolean;
  sync_error?: string | null;
  edit_blocked?: string | null;
  completed_at?: string | null;
  notes?: string | null;
  rrule?: string | null;
};

export type When =
  | { allDay: boolean; start: string; end: string }
  | { due: string | null };

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

export function dayOf(iso: string, tz: string): string {
  if (DATE_ONLY.test(iso)) return iso;
  // en-CA formats as YYYY-MM-DD
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" })
    .format(new Date(iso));
}

export function todayIn(tz: string, now: Date = new Date()): string {
  return dayOf(now.toISOString(), tz);
}

export function addDays(day: string, n: number): string {
  const d = new Date(`${day}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

export function weekDays(from: string): string[] {
  return Array.from({ length: 7 }, (_, i) => addDays(from, i));
}

/** Local days an item appears on. Timed events show on their start day. */
export function daysOf(item: Item, tz: string): string[] {
  if (item.kind === "task") return item.due ? [dayOf(item.due, tz)] : [];
  if (!item.start) return [];
  if (!item.all_day) return [dayOf(item.start, tz)];
  const out: string[] = [];
  for (let d = item.start; d < (item.end ?? addDays(item.start, 1)); d = addDays(d, 1)) out.push(d);
  return out.length ? out : [item.start];
}

function rank(item: Item): [number, string] {
  if (item.kind === "task") return [2, item.due ?? ""];
  if (item.all_day) return [0, item.start ?? ""];
  return [1, item.start ?? ""];
}

export function compareItems(a: Item, b: Item): number {
  const [ra, ka] = rank(a);
  const [rb, kb] = rank(b);
  return ra - rb || ka.localeCompare(kb) || a.title.localeCompare(b.title);
}

export function groupByDay(items: Item[], tz: string, only?: string): { day: string; items: Item[] }[] {
  const byDay = new Map<string, Item[]>();
  for (const item of items) {
    for (const day of daysOf(item, tz)) {
      if (only && day !== only) continue;
      if (!byDay.has(day)) byDay.set(day, []);
      byDay.get(day)!.push(item);
    }
  }
  return [...byDay.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([day, list]) => ({ day, items: list.sort(compareItems) }));
}

/** Timed events that overlap a new timed event. All-day events and tasks never conflict. */
export function conflicts(
  when: { allDay: boolean; start: string; end: string },
  items: Item[],
  skipId?: string,
): Item[] {
  if (when.allDay) return [];
  const s = Date.parse(when.start);
  const e = Math.max(Date.parse(when.end), s + 1);
  return items.filter((i) => {
    if (i.kind !== "event" || i.all_day || !i.start || !i.end || i.id === skipId) return false;
    const is = Date.parse(i.start);
    const ie = Math.max(Date.parse(i.end), is + 1);
    return is < e && s < ie;
  });
}

export function formatDay(day: string): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short" })
    .format(new Date(`${day}T12:00:00Z`))
    .replace(",", "");
}

export function formatTime(iso: string, tz: string): string {
  return new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
    .format(new Date(iso));
}

export function formatWhen(when: When, tz: string): string {
  if ("due" in when) {
    if (!when.due) return "No due date";
    const day = formatDay(dayOf(when.due, tz));
    return DATE_ONLY.test(when.due) ? `Due ${day}` : `Due ${day}, ${formatTime(when.due, tz)}`;
  }
  if (when.allDay) {
    const last = addDays(when.end, -1);
    return last <= when.start ? `${formatDay(when.start)}, all day` : `${formatDay(when.start)} – ${formatDay(last)}`;
  }
  const d0 = dayOf(when.start, tz);
  const d1 = dayOf(when.end, tz);
  const t0 = formatTime(when.start, tz);
  const t1 = formatTime(when.end, tz);
  if (d0 === d1) return `${formatDay(d0)}, ${t0}–${t1}`;
  return `${formatDay(d0)}, ${t0} – ${formatDay(d1)}, ${t1}`;
}

export function itemWhen(item: Item): When {
  if (item.kind === "task") return { due: item.due };
  return { allDay: item.all_day, start: item.start!, end: item.end! };
}

/** Monday-first weeks covering a month (month is 1-12). */
export function monthGrid(year: number, month: number): string[][] {
  const first = `${year}-${String(month).padStart(2, "0")}-01`;
  const weekday = (new Date(`${first}T12:00:00Z`).getUTCDay() + 6) % 7; // Mon = 0
  let day = addDays(first, -weekday);
  const next = month === 12 ? `${year + 1}-01-01` : `${year}-${String(month + 1).padStart(2, "0")}-01`;
  const weeks: string[][] = [];
  while (day < next) {
    weeks.push(weekDays(day));
    day = addDays(day, 7);
  }
  return weeks;
}

const DAY_NAMES: Record<string, string> = { MO: "Mon", TU: "Tue", WE: "Wed", TH: "Thu", FR: "Fri", SA: "Sat", SU: "Sun" };
const UNITS: Record<string, string> = { DAILY: "day", WEEKLY: "week", MONTHLY: "month", YEARLY: "year" };

/** "FREQ=WEEKLY;BYDAY=MO,WE" -> "Repeats every Mon, Wed". */
export function repeatText(rrule: string): string {
  const parts = Object.fromEntries(rrule.split(";").map((p) => p.split("=") as [string, string]));
  const unit = UNITS[parts.FREQ] ?? "time";
  const n = Number(parts.INTERVAL ?? 1);
  const days = parts.BYDAY ? parts.BYDAY.split(",").map((d) => DAY_NAMES[d.slice(-2)] ?? d).join(", ") : "";
  let text: string;
  if (n > 1) text = `Repeats every ${n} ${unit}s${days ? ` on ${days}` : ""}`;
  else text = `Repeats every ${days && parts.FREQ === "WEEKLY" ? days : unit}`;
  if (parts.UNTIL) {
    const u = parts.UNTIL;
    const day = `${u.slice(0, 4)}-${u.slice(4, 6)}-${u.slice(6, 8)}`;
    text += ` until ${new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" }).format(new Date(`${day}T12:00:00Z`))}`;
  }
  if (parts.COUNT) text += `, ${parts.COUNT} times`;
  return text;
}
