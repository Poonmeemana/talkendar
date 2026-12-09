import { describe, expect, it } from "vitest";
import {
  addDays,
  conflicts,
  daysOf,
  formatWhen,
  groupByDay,
  monthGrid,
  repeatText,
  todayIn,
  weekDays,
  type Item,
} from "@/lib/calendar";

const TZ = "Asia/Bangkok";

const timed = (title: string, start: string, end: string, extra: Partial<Item> = {}): Item => ({
  id: title, kind: "event", title, all_day: false, start, end, due: null, calendar_id: null, ...extra,
});
const allDay = (title: string, start: string, end: string): Item => ({
  id: title, kind: "event", title, all_day: true, start, end, due: null, calendar_id: null,
});
const task = (title: string, due: string | null): Item => ({
  id: title, kind: "task", title, all_day: false, start: null, end: null, due, calendar_id: null,
});

describe("days", () => {
  it("todayIn uses the calendar timezone", () => {
    // 9 Dec 18:00 UTC is already 10 Dec in Bangkok
    expect(todayIn(TZ, new Date("2026-12-09T18:00:00Z"))).toBe("2026-12-10");
  });

  it("addDays crosses months and years", () => {
    expect(addDays("2026-12-30", 3)).toBe("2027-01-02");
  });

  it("weekDays gives 7 days from today", () => {
    expect(weekDays("2026-12-30")).toEqual([
      "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03", "2027-01-04", "2027-01-05",
    ]);
  });

  it("daysOf: timed event uses its local day", () => {
    expect(daysOf(timed("late", "2026-12-09T18:30:00Z", "2026-12-09T19:00:00Z"), TZ)).toEqual(["2026-12-10"]);
  });

  it("daysOf: multi-day all-day event covers each day (end exclusive)", () => {
    expect(daysOf(allDay("trip", "2026-12-24", "2026-12-27"), TZ)).toEqual(["2026-12-24", "2026-12-25", "2026-12-26"]);
  });

  it("daysOf: tasks use their due day; no due means no day", () => {
    expect(daysOf(task("rent", "2026-12-11"), TZ)).toEqual(["2026-12-11"]);
    expect(daysOf(task("rent", "2026-12-11T17:30:00Z"), TZ)).toEqual(["2026-12-12"]);
    expect(daysOf(task("someday", null), TZ)).toEqual([]);
  });
});

describe("groupByDay", () => {
  const items = [
    timed("b", "2026-12-10T07:00:00Z", "2026-12-10T08:00:00Z"),
    allDay("trip", "2026-12-10", "2026-12-12"),
    timed("a", "2026-12-10T02:00:00Z", "2026-12-10T03:00:00Z"),
    task("rent", "2026-12-11"),
  ];

  it("groups by local day, all-day first, then by time", () => {
    expect(groupByDay(items, TZ).map((g) => [g.day, g.items.map((i) => i.title)])).toEqual([
      ["2026-12-10", ["trip", "a", "b"]],
      ["2026-12-11", ["trip", "rent"]],
    ]);
  });

  it("filters to one day", () => {
    expect(groupByDay(items, TZ, "2026-12-11").map((g) => g.day)).toEqual(["2026-12-11"]);
  });
});

describe("conflicts", () => {
  const existing = [
    timed("standup", "2026-12-10T02:00:00Z", "2026-12-10T02:30:00Z"),
    timed("lunch", "2026-12-10T05:00:00Z", "2026-12-10T06:00:00Z"),
    allDay("holiday", "2026-12-10", "2026-12-11"),
    task("rent", "2026-12-10"),
  ];

  it("finds timed events that overlap", () => {
    expect(conflicts({ allDay: false, start: "2026-12-10T05:30:00Z", end: "2026-12-10T06:30:00Z" }, existing)
      .map((i) => i.title)).toEqual(["lunch"]);
  });

  it("touching edges are not a conflict", () => {
    expect(conflicts({ allDay: false, start: "2026-12-10T06:00:00Z", end: "2026-12-10T07:00:00Z" }, existing)).toEqual([]);
  });

  it("ignores all-day events and tasks on both sides", () => {
    expect(conflicts({ allDay: true, start: "2026-12-10", end: "2026-12-11" }, existing)).toEqual([]);
  });

  it("can skip the event being edited", () => {
    expect(conflicts({ allDay: false, start: "2026-12-10T05:00:00Z", end: "2026-12-10T06:00:00Z" }, existing, "lunch"))
      .toEqual([]);
  });
});

describe("formatWhen", () => {
  it.each([
    [{ allDay: false, start: "2026-12-10T07:00:00Z", end: "2026-12-10T08:00:00Z" }, "Thu 10 Dec, 14:00–15:00"],
    [{ allDay: true, start: "2026-12-10", end: "2026-12-11" }, "Thu 10 Dec, all day"],
    [{ allDay: true, start: "2026-12-24", end: "2026-12-27" }, "Thu 24 Dec – Sat 26 Dec"],
    [{ allDay: false, start: "2026-12-10T16:00:00Z", end: "2026-12-10T18:00:00Z" }, "Thu 10 Dec, 23:00 – Fri 11 Dec, 01:00"],
    [{ due: "2026-12-11" }, "Due Fri 11 Dec"],
    [{ due: "2026-12-11T10:00:00Z" }, "Due Fri 11 Dec, 17:00"],
    [{ due: null }, "No due date"],
  ])("%j -> %s", (when, expected) => {
    expect(formatWhen(when, TZ)).toBe(expected);
  });
});

describe("monthGrid", () => {
  it("returns Monday-first weeks covering the month", () => {
    const weeks = monthGrid(2026, 12);
    expect(weeks[0][0]).toBe("2026-11-30"); // Mon before 1 Dec (a Tuesday)
    expect(weeks.at(-1)!.at(-1)).toBe("2027-01-03");
    expect(weeks.every((w) => w.length === 7)).toBe(true);
    expect(weeks.length).toBe(5);
  });
});

describe("repeatText", () => {
  it.each([
    ["FREQ=DAILY", "Repeats every day"],
    ["FREQ=WEEKLY", "Repeats every week"],
    ["FREQ=WEEKLY;BYDAY=MO,WE", "Repeats every Mon, Wed"],
    ["FREQ=WEEKLY;INTERVAL=2;BYDAY=FR", "Repeats every 2 weeks on Fri"],
    ["FREQ=MONTHLY", "Repeats every month"],
    ["FREQ=YEARLY", "Repeats every year"],
    ["FREQ=WEEKLY;BYDAY=MO;UNTIL=20270131T000000Z", "Repeats every Mon until 31 Jan 2027"],
    ["FREQ=DAILY;COUNT=5", "Repeats every day, 5 times"],
  ])("%s -> %s", (rule, text) => {
    expect(repeatText(rule)).toBe(text);
  });
});
