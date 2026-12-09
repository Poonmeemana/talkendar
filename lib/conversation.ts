/** Group a conversation into exchanges: each user question with what came back (answer or error). */
export function exchanges<T extends { role: string }>(turns: T[]): T[][] {
  const out: T[][] = [];
  for (const t of turns) {
    if (t.role === "user" || out.length === 0) out.push([t]);
    else out[out.length - 1].push(t);
  }
  return out;
}
