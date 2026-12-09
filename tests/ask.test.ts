import { describe, expect, it } from "vitest";
import { isAsk } from "@/lib/ask";
import { parse } from "@/lib/parser";

const NOW = new Date("2026-12-09T03:00:00Z");
const UPCOMING = ["Dentist", "Team lunch", "Gym"];
const ask = (text: string, titles = UPCOMING) => isAsk(text, parse(text, { now: NOW, tz: "Asia/Bangkok" }), titles);

describe("ask or add", () => {
  it.each([
    // ends with ?
    ["anything on friday?", true],
    ["lunch with Ann?", true],
    // question words
    ["what's on tomorrow", true],
    ["which days are free next week", true],
    ["when is my next dentist", true],
    ["where is the board review", true],
    ["who am I meeting on Thu", true],
    ["how busy is December", true],
    ["is Friday free", true],
    ["are there any events on 25/12", true],
    ["can I fit a haircut on Sat", true],
    // summary always asks, even with a date
    ["summary of December", true],
    ["summary of next week", true],
    ["summarize this month", true],
    ["summary", true],
    // edit words always ask
    ["reschedule gym to 8am", true],
    ["delete the gym session", true],
    ["cancel all my work meetings next week", true],
    ["rename gym to yoga", true],
    // do/show/find/list + I/we/you/me/my always ask
    ["do I have anything tomorrow", true],
    ["do we have plans sat", true],
    ["show me friday", true],
    ["show my week", true],
    ["find my dentist appointment", true],
    ["list my tasks", true],
    // change/move + a title of an upcoming event: edit
    ["change dentist to 4pm", true],
    ["move my dentist to 4pm", true],
    ["move team lunch to 1pm", true],
    // change/move + no matching event: new event
    ["change oil sat", false],
    ["move house 20/12", false],
    // do/show/find/list with a date: event; without: ask
    ["do laundry sat", false],
    ["show at Siam Paragon 7pm", false],
    ["find gift for Ploy by Fri", false],
    ["list events next week", false],
    ["do laundry", true],
    ["find a plumber", true],
    // everything else: event
    ["dentist tmr 2pm", false],
    ["meeting at 23/12 14:00", false],
    ["gym every Mon Wed 7am", false],
    ["pay rent by Fri !high", false],
    ["Isabel's birthday 3/1", false], // "is" must be a whole word
    ["canoe trip sat", false],
    ["whatsapp call 9pm", false],
  ])("%s -> ask=%s", (text, expected) => {
    expect(ask(text)).toBe(expected);
  });

  it("change/move matching ignores case and needs a real event", () => {
    expect(ask("change dentist to 4pm", [])).toBe(false);
    expect(ask("Change DENTIST to 4pm", ["dentist check"])).toBe(true);
  });

  it("empty text is not a question", () => {
    expect(ask("  ")).toBe(false);
  });
});
