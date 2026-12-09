/**
 * English quick-add parser: "meeting 23/12 2pm" -> event, "pay rent by Fri !high" -> task.
 * chrono-node (en.GB, so numeric dates are DD/MM) does the date/time work; the rules here add
 * shorthands, recurrence (RRULE), tasks and priority, and build a clean title.
 *
 * Output times: timed events/dues are UTC ISO strings; all-day values are local "YYYY-MM-DD"
 * dates (all-day end is exclusive).
 */
import * as chrono from "chrono-node";

export type Priority = "high" | "medium" | "low";

export type ParseResult = {
  kind: "event" | "task";
  title: string;
  start: string | null;
  end: string | null;
  allDay: boolean;
  rrule: string | null;
  due: string | null;
  priority: Priority | null;
  confidence: "high" | "low";
};

export type ParseOptions = { now?: Date; tz?: string };

const HOUR = 3_600_000;
const DAY_CODES = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"] as const;
const DAY = String.raw`(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)`;
const MONTH = String.raw`(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)`;
// Words that only glue a date to the title ("meeting at 23/12", "lunch on Fri").
const CONNECTOR_BEFORE = /(?:^|\s)(?:at|on|by|due|from|@)\s*$/i;
const PART_OF_DAY = /\b(?:tonight|morning|afternoon|evening|night)\b/i;

export function parse(input: string, opts: ParseOptions = {}): ParseResult {
  const now = opts.now ?? new Date();
  const tz = opts.tz ?? "Asia/Bangkok";
  let text = normalize(input);

  // Priority: "!high", "!med", "!medium", "!low". Any priority makes it a task.
  let priority: Priority | null = null;
  text = text.replace(/(^|\s)!(high|medium|med|low)\b/i, (_, lead: string, p: string) => {
    const v = p.toLowerCase();
    priority = v === "med" ? "medium" : (v as Priority);
    return lead;
  });

  // Recurrence: removed from the text before chrono sees it.
  const rec = extractRecurrence(text);
  text = rec.text;

  const ref = { instant: now, timezone: offsetMinutes(tz, now) };
  const found = findDate(text, ref);

  let isTask = priority !== null;
  let title = text;
  if (found) {
    if (/(?:^|\s)(?:by|due)\s*$/i.test(text.slice(0, found.index))) isTask = true;
    title = removeSpans(text, found.spans);
  }
  title = cleanTitle(title);

  const result: ParseResult = {
    kind: isTask ? "task" : "event",
    title,
    start: null,
    end: null,
    allDay: false,
    rrule: rec.rrule,
    due: null,
    priority,
    confidence: found || rec.rrule || isTask ? "high" : "low",
  };

  if (isTask) {
    result.rrule = null;
    if (found) result.due = found.timed ? found.start.toISOString() : localDate(found.start, tz);
    return result;
  }

  if (!found && !rec.rrule) return result;

  // Start of the event (and of the first occurrence for recurring events).
  let start = found?.start ?? now;
  const timed = found?.timed ?? false;
  const duration = found?.end ? found.end.getTime() - found.start.getTime() : HOUR;
  if (rec.byDay) start = firstOccurrence(rec.byDay, start, timed, now, tz);

  if (timed) {
    result.start = start.toISOString();
    result.end = new Date(start.getTime() + duration).toISOString();
  } else {
    result.allDay = true;
    result.start = localDate(start, tz);
    result.end = addDays(result.start, 1);
  }
  return result;
}

// ---------- text normalisation ----------

function normalize(input: string): string {
  return input
    .replace(/\b(?:tmrw|tmr|tmw)\b/gi, "tomorrow")
    .replace(/\btdy\b/gi, "today")
    // en.GB reads "Dec 25" as December 2025; "25 Dec" is unambiguous.
    .replace(new RegExp(String.raw`\b(${MONTH})\s+(\d{1,2})(?:st|nd|rd|th)?\b(?![:.]\d)(?!\s*(?:am|pm)\b)`, "gi"), "$2 $1")
    .trim();
}

function cleanTitle(s: string): string {
  let t = s.replace(/\s+/g, " ").trim();
  for (;;) {
    const next = t
      .replace(/^(?:at|on|by|due|from|@|[,\-–])\s*/i, "")
      .replace(/\s*(?:\b(?:at|on|by|due|from)|@|[,\-–])$/i, "")
      .trim();
    if (next === t) return t;
    t = next;
  }
}

/** Cut each [start, end) span out, plus a connector word right before it ("at", "on", "by"...). */
function removeSpans(text: string, spans: [number, number][]): string {
  let out = text;
  for (const [s, e] of [...spans].sort((a, b) => b[0] - a[0])) {
    const before = out.slice(0, s);
    const m = before.match(CONNECTOR_BEFORE);
    const cut = m ? s - m[0].length : s;
    out = `${out.slice(0, cut)} ${out.slice(e)}`;
  }
  return out;
}

// ---------- recurrence ----------

type Recurrence = { text: string; rrule: string | null; byDay: string[] | null };

function extractRecurrence(text: string): Recurrence {
  const take = (re: RegExp, build: (m: RegExpMatchArray) => { rrule: string; byDay?: string[] }): Recurrence | null => {
    const m = text.match(re);
    if (!m || m.index === undefined) return null;
    const r = build(m);
    return { text: `${text.slice(0, m.index)} ${text.slice(m.index + m[0].length)}`, rrule: r.rrule, byDay: r.byDay ?? null };
  };
  const FREQ: Record<string, string> = { day: "DAILY", week: "WEEKLY", month: "MONTHLY", year: "YEARLY" };
  const weekdays = ["MO", "TU", "WE", "TH", "FR"];

  return (
    take(/\bevery\s+(\d+)\s+(day|week|month|year)s?\b/i, (m) => ({
      rrule: `FREQ=${FREQ[m[2].toLowerCase()]};INTERVAL=${m[1]}`,
    })) ??
    take(/\bevery\s+other\s+(day|week|month|year)\b/i, (m) => ({ rrule: `FREQ=${FREQ[m[1].toLowerCase()]};INTERVAL=2` })) ??
    take(/\b(?:every\s+weekday|weekdays)\b/i, () => ({ rrule: `FREQ=WEEKLY;BYDAY=${weekdays.join(",")}`, byDay: weekdays })) ??
    take(new RegExp(String.raw`\bevery\s+(${DAY}(?:\s*(?:,|and|&)?\s*${DAY})*)\b`, "i"), (m) => {
      const days = [...m[1].matchAll(new RegExp(DAY, "gi"))].map((d) => dayCode(d[0]));
      const unique = DAY_CODES.slice(1).concat("SU").filter((c) => days.includes(c)); // MO..SU order
      return { rrule: `FREQ=WEEKLY;BYDAY=${unique.join(",")}`, byDay: unique };
    }) ??
    take(/\b(?:every\s+day|daily)\b/i, () => ({ rrule: "FREQ=DAILY" })) ??
    take(/\b(?:every\s+week|weekly)\b/i, () => ({ rrule: "FREQ=WEEKLY" })) ??
    take(/\b(?:every\s+month|monthly)\b/i, () => ({ rrule: "FREQ=MONTHLY" })) ??
    take(/\b(?:every\s+year|yearly|annually)\b/i, () => ({ rrule: "FREQ=YEARLY" })) ?? {
      text,
      rrule: null,
      byDay: null,
    }
  );
}

function dayCode(word: string): string {
  const w = word.toLowerCase().slice(0, 2);
  return { mo: "MO", tu: "TU", we: "WE", th: "TH", fr: "FR", sa: "SA", su: "SU" }[w]!;
}

/** First day (from today) in byDay; for timed events it must still be in the future. */
function firstOccurrence(byDay: string[], start: Date, timed: boolean, now: Date, tz: string): Date {
  const offset = offsetMinutes(tz, now) * 60_000;
  const local = new Date(start.getTime() + offset); // UTC fields now read as local wall time
  const todayLocal = new Date(now.getTime() + offset);
  for (let i = 0; i < 14; i++) {
    const d = new Date(Date.UTC(
      todayLocal.getUTCFullYear(), todayLocal.getUTCMonth(), todayLocal.getUTCDate() + i,
      local.getUTCHours(), local.getUTCMinutes(),
    ) - offset);
    const code = DAY_CODES[new Date(d.getTime() + offset).getUTCDay()];
    if (byDay.includes(code) && (!timed || d > now)) return d;
  }
  return start;
}

// ---------- chrono ----------

type Found = { index: number; start: Date; end: Date | null; timed: boolean; spans: [number, number][] };

function findDate(text: string, ref: chrono.ParsingReference): Found | null {
  const results = chrono.en.GB.parse(text, ref, { forwardDate: true });
  if (results.length === 0) return null;
  const spans = (rs: chrono.ParsedResult[]) => rs.map((r) => [r.index, r.index + r.text.length] as [number, number]);

  let r = results[0];
  let used = [results[0]];
  // "9:30-11 Mon" comes back as two results (time, day): parse them together as "Mon 9:30-11".
  if (results.length > 1) {
    const [a, b] = results;
    for (const combo of [`${b.text} ${a.text}`, `${a.text} ${b.text}`]) {
      const merged = chrono.en.GB.parse(combo, ref, { forwardDate: true });
      if (merged.length === 1 && merged[0].text.length === combo.length) {
        r = merged[0];
        used = [a, b];
        break;
      }
    }
  }

  return {
    index: used[0].index,
    start: r.start.date(),
    end: r.end?.date() ?? null,
    timed: r.start.isCertain("hour") || PART_OF_DAY.test(r.text),
    spans: spans(used),
  };
}

// ---------- time zone helpers ----------

/** Minutes east of UTC for `tz` at `at` (e.g. Asia/Bangkok -> 420). */
function offsetMinutes(tz: string, at: Date): number {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
    }).formatToParts(at).map((p) => [p.type, p.value]),
  );
  const asUtc = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute, +parts.second);
  return Math.round((asUtc - at.getTime()) / 60_000);
}

function localDate(d: Date, tz: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}

function addDays(date: string, n: number): string {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
