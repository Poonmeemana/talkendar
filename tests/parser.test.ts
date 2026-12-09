import { describe, expect, it } from "vitest";
import { parse, type ParseResult } from "@/lib/parser";

// Fixed "now": Wednesday 9 Dec 2026, 10:00 in Bangkok (UTC+7) = 03:00 UTC.
const NOW = new Date("2026-12-09T03:00:00Z");
const p = (text: string) => parse(text, { now: NOW, tz: "Asia/Bangkok" });

// All-day: start/end are local dates ("YYYY-MM-DD", end exclusive).
const allDay = (title: string, start: string, end: string) => ({
  kind: "event", title, allDay: true, start, end, confidence: "high",
}) as const;
// Timed: start/end are UTC ISO strings.
const timed = (title: string, start: string, end: string) => ({
  kind: "event", title, allDay: false, start: `${start}:00.000Z`, end: `${end}:00.000Z`, confidence: "high",
}) as const;
const task = (title: string, due: string | null, priority: ParseResult["priority"] = null) => ({
  kind: "task", title, due, priority, start: null, end: null, rrule: null, confidence: "high",
}) as const;

const cases: [string, Partial<ParseResult>][] = [
  // --- DD/MM dates (never US order) ---
  ["meeting 23/12", allDay("meeting", "2026-12-23", "2026-12-24")],
  ["meeting at 23/12", allDay("meeting", "2026-12-23", "2026-12-24")],
  ["dentist 23/12/2027", allDay("dentist", "2027-12-23", "2027-12-24")],
  ["trip 31/12/26", allDay("trip", "2026-12-31", "2027-01-01")],
  ["party 5/1", allDay("party", "2027-01-05", "2027-01-06")],
  ["review 2/12", allDay("review", "2027-12-02", "2027-12-03")], // past date rolls to next year
  ["call 9/12", allDay("call", "2026-12-09", "2026-12-10")], // today stays today
  ["meeting 23/12 2pm", timed("meeting", "2026-12-23T07:00", "2026-12-23T08:00")],
  ["meeting 23/12 at 14:00", timed("meeting", "2026-12-23T07:00", "2026-12-23T08:00")],
  ["meeting on 23/12 at 2pm", timed("meeting", "2026-12-23T07:00", "2026-12-23T08:00")],
  ["workshop 23/12 9am-5pm", timed("workshop", "2026-12-23T02:00", "2026-12-23T10:00")],
  ["date 9/12 8pm", timed("date", "2026-12-09T13:00", "2026-12-09T14:00")],

  // --- month names ---
  ["xmas dinner dec 25", allDay("xmas dinner", "2026-12-25", "2026-12-26")],
  ["xmas dinner 25 Dec", allDay("xmas dinner", "2026-12-25", "2026-12-26")],
  ["launch December 25 3pm", timed("launch", "2026-12-25T08:00", "2026-12-25T09:00")],
  ["holiday jan 5", allDay("holiday", "2027-01-05", "2027-01-06")],
  ["concert 14th Feb 8pm", timed("concert", "2027-02-14T13:00", "2027-02-14T14:00")],

  // --- relative days ---
  ["gym tmr", allDay("gym", "2026-12-10", "2026-12-11")],
  ["gym tmrw 7am", timed("gym", "2026-12-10T00:00", "2026-12-10T01:00")],
  ["dentist tomorrow 2pm", timed("dentist", "2026-12-10T07:00", "2026-12-10T08:00")],
  ["standup today 11am", timed("standup", "2026-12-09T04:00", "2026-12-09T05:00")],
  ["call mom tdy", allDay("call mom", "2026-12-09", "2026-12-10")],
  ["lunch with Ann next Fri", allDay("lunch with Ann", "2026-12-18", "2026-12-19")],
  ["dinner next Fri 7pm", timed("dinner", "2026-12-18T12:00", "2026-12-18T13:00")],
  ["haircut Fri", allDay("haircut", "2026-12-11", "2026-12-12")],
  ["haircut on Friday", allDay("haircut", "2026-12-11", "2026-12-12")],
  ["hike this Sat", allDay("hike", "2026-12-12", "2026-12-13")],
  ["meeting Mon 3pm", timed("meeting", "2026-12-14T08:00", "2026-12-14T09:00")],
  ["review in 2 days", allDay("review", "2026-12-11", "2026-12-12")],
  ["drinks tonight", timed("drinks", "2026-12-09T15:00", "2026-12-09T16:00")],
  ["run tomorrow morning", timed("run", "2026-12-09T23:00", "2026-12-10T00:00")],
  ["movie this evening", timed("movie", "2026-12-09T13:00", "2026-12-09T14:00")],

  // --- times ---
  ["call 2pm", timed("call", "2026-12-09T07:00", "2026-12-09T08:00")],
  ["coffee 9am", timed("coffee", "2026-12-10T02:00", "2026-12-10T03:00")], // already past today
  ["sync 14:00", timed("sync", "2026-12-09T07:00", "2026-12-09T08:00")],
  ["sync 2:30pm", timed("sync", "2026-12-09T07:30", "2026-12-09T08:30")],
  ["lunch noon", timed("lunch", "2026-12-09T05:00", "2026-12-09T06:00")],
  ["call at 4pm", timed("call", "2026-12-09T09:00", "2026-12-09T10:00")],
  ["call 3pm to 5pm", timed("call", "2026-12-09T08:00", "2026-12-09T10:00")],
  ["class 2-4pm tomorrow", timed("class", "2026-12-10T07:00", "2026-12-10T09:00")],
  ["meeting 9:30-11 Mon", timed("meeting", "2026-12-14T02:30", "2026-12-14T04:00")],
  ["lunch 12:30 tomorrow", timed("lunch", "2026-12-10T05:30", "2026-12-10T06:30")],
  ["Team Meeting @ 3pm", timed("Team Meeting", "2026-12-09T08:00", "2026-12-09T09:00")],

  // --- recurrence ---
  ["yoga every Mon Wed", { ...allDay("yoga", "2026-12-09", "2026-12-10"), rrule: "FREQ=WEEKLY;BYDAY=MO,WE" }],
  ["yoga every Mon Wed 7pm", { ...timed("yoga", "2026-12-09T12:00", "2026-12-09T13:00"), rrule: "FREQ=WEEKLY;BYDAY=MO,WE" }],
  // Wed 7am has already passed, so the first one is Fri
  ["gym every Mon, Wed and Fri 7am", { ...timed("gym", "2026-12-11T00:00", "2026-12-11T01:00"), rrule: "FREQ=WEEKLY;BYDAY=MO,WE,FR" }],
  ["yoga every tuesday and thursday", { ...allDay("yoga", "2026-12-10", "2026-12-11"), rrule: "FREQ=WEEKLY;BYDAY=TU,TH" }],
  ["standup every weekday 9:30", { ...timed("standup", "2026-12-10T02:30", "2026-12-10T03:30"), rrule: "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR" }],
  ["standup weekdays 9am", { ...timed("standup", "2026-12-10T02:00", "2026-12-10T03:00"), rrule: "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR" }],
  ["water plants every day", { ...allDay("water plants", "2026-12-09", "2026-12-10"), rrule: "FREQ=DAILY" }],
  ["journal daily 9pm", { ...timed("journal", "2026-12-09T14:00", "2026-12-09T15:00"), rrule: "FREQ=DAILY" }],
  ["team sync weekly Fri 4pm", { ...timed("team sync", "2026-12-11T09:00", "2026-12-11T10:00"), rrule: "FREQ=WEEKLY" }],
  ["pay rent every month on 1/1", { ...allDay("pay rent", "2027-01-01", "2027-01-02"), rrule: "FREQ=MONTHLY" }],
  ["mom's birthday every year 3/5", { ...allDay("mom's birthday", "2027-05-03", "2027-05-04"), rrule: "FREQ=YEARLY" }],
  ["review every 2 weeks Fri", { ...allDay("review", "2026-12-11", "2026-12-12"), rrule: "FREQ=WEEKLY;INTERVAL=2" }],
  ["cleaning every other week Sat", { ...allDay("cleaning", "2026-12-12", "2026-12-13"), rrule: "FREQ=WEEKLY;INTERVAL=2" }],

  // --- tasks ---
  ["pay rent by Fri", task("pay rent", "2026-12-11")],
  ["submit report by 23/12", task("submit report", "2026-12-23")],
  ["submit report by Fri 5pm", task("submit report", "2026-12-11T10:00:00.000Z")],
  ["pay rent by Fri !high", task("pay rent", "2026-12-11", "high")],
  ["call bank !high", task("call bank", null, "high")],
  ["buy milk tmr !low", task("buy milk", "2026-12-10", "low")],
  ["send invoice due 15/12", task("send invoice", "2026-12-15")],
  ["taxes by 31/12 !med", task("taxes", "2026-12-31", "medium")],
  ["draft plan !medium by Mon", task("draft plan", "2026-12-14", "medium")],
  ["book flights by tmr", task("book flights", "2026-12-10")],
  ["pay rent by Fri to landlord", task("pay rent to landlord", "2026-12-11")],

  // --- titles and edge cases ---
  ["  Meeting   23/12  ", allDay("Meeting", "2026-12-23", "2026-12-24")],
  ["Call Bob on Fri", allDay("Call Bob", "2026-12-11", "2026-12-12")],
  ["lunch on Fri with Ann", allDay("lunch with Ann", "2026-12-11", "2026-12-12")],
  ["meeting at 3pm with Bob", timed("meeting with Bob", "2026-12-09T08:00", "2026-12-09T09:00")],
  ["buy milk", { kind: "event", title: "buy milk", start: null, end: null, due: null, rrule: null, confidence: "low" }],
  ["", { title: "", start: null, confidence: "low" }],
];

describe("parse", () => {
  it.each(cases)("%s", (input, expected) => {
    expect(p(input)).toMatchObject(expected);
  });

  it("has at least 60 phrases", () => {
    expect(cases.length).toBeGreaterThanOrEqual(60);
  });

  it("uses the given timezone", () => {
    expect(parse("call 2pm", { now: NOW, tz: "UTC" })).toMatchObject({
      start: "2026-12-09T14:00:00.000Z",
      end: "2026-12-09T15:00:00.000Z",
    });
  });

  it("defaults to Asia/Bangkok", () => {
    expect(parse("call 2pm", { now: NOW }).start).toBe("2026-12-09T07:00:00.000Z");
  });

  it("events have no due date or priority", () => {
    expect(p("meeting 23/12 2pm")).toMatchObject({ due: null, priority: null, rrule: null });
  });
});
