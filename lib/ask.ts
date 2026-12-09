// Is a sentence typed into the box a question for the assistant, or a new event/task?
// Rules agreed with the owner (Phase 2, Step 4); tests in tests/ask.test.ts.
import type { ParseResult } from "@/lib/parser";

const QUESTION = new Set(["what", "which", "when", "where", "who", "how", "is", "are", "can"]);
const ALWAYS = new Set(["summary", "summarize", "summarise", "reschedule", "delete", "cancel", "rename"]);
const LOOKUP = new Set(["do", "show", "find", "list"]);
const PEOPLE = new Set(["i", "we", "you", "me", "my"]);
const EDIT = new Set(["change", "move"]);
const FILLER = /^(?:my|the|our)\s+/;

function words(text: string): string[] {
  return text
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w.replace(/['’]s$/, "").replace(/[^\p{L}\p{N}]+$/u, ""));
}

/** Does the text after "change"/"move" name one of the upcoming events? */
function namesEvent(rest: string, titles: string[]): boolean {
  const target = rest.toLowerCase().replace(FILLER, "").trim();
  const first = target.split(/\s+/)[0] ?? "";
  return titles.some((t) => {
    const title = t.toLowerCase().trim();
    return !!title && (target.startsWith(title) || (first.length >= 3 && title.startsWith(first)));
  });
}

export function isAsk(text: string, parsed: ParseResult | null, upcomingTitles: string[]): boolean {
  const t = text.trim();
  if (!t) return false;
  if (t.endsWith("?")) return true;
  const [first = "", second = ""] = words(t);
  if (QUESTION.has(first) || ALWAYS.has(first)) return true;
  if (LOOKUP.has(first) && PEOPLE.has(second)) return true;
  if (EDIT.has(first)) return namesEvent(t.slice(t.indexOf(" ") + 1), upcomingTitles);
  if (LOOKUP.has(first)) return !(parsed && (parsed.start || parsed.due || parsed.rrule));
  return false;
}
