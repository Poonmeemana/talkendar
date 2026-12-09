import { describe, expect, it } from "vitest";
import { exchanges } from "@/lib/conversation";

const u = (text: string) => ({ role: "user" as const, text });
const a = (text: string) => ({ role: "assistant" as const, text });
const e = (text: string) => ({ role: "error" as const, text });

describe("exchanges", () => {
  it("pairs each question with what came back", () => {
    expect(exchanges([u("q1"), a("a1"), u("q2"), e("busy"), u("q3"), a("a3")])).toEqual([
      [u("q1"), a("a1")],
      [u("q2"), e("busy")],
      [u("q3"), a("a3")],
    ]);
  });

  it("a question still waiting is its own exchange", () => {
    expect(exchanges([u("q1"), a("a1"), u("q2")])).toEqual([[u("q1"), a("a1")], [u("q2")]]);
  });

  it("empty", () => {
    expect(exchanges([])).toEqual([]);
  });
});
