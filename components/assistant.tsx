"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { applyProposal, type Chip, type Proposal } from "@/hooks/calendar-data";
import { formatDay } from "@/lib/calendar";
import { exchanges } from "@/lib/conversation";

export type Turn =
  | { role: "user"; text: string }
  | { role: "assistant"; text: string; proposals: Proposal[]; events: Chip[] }
  | { role: "error"; text: string };

export function Conversation({
  turns,
  pending,
  onOpen,
  onNew,
}: {
  turns: Turn[];
  pending: boolean;
  onOpen: (chip: Chip) => void;
  onNew: () => void;
}) {
  // Only the latest question and answer show; earlier ones fold away (kept mounted so card states survive).
  const [openedAt, setOpenedAt] = useState(-1); // number of exchanges when "Show earlier" was tapped
  const groups = exchanges(turns);
  if (groups.length === 0) return null;
  const earlier = groups.length - 1;
  const showEarlier = openedAt === groups.length;
  return (
    <section aria-label="Conversation with the assistant" className="mt-6 space-y-5">
      {earlier > 0 && (
        <button
          type="button"
          aria-expanded={showEarlier}
          onClick={() => setOpenedAt(showEarlier ? -1 : groups.length)}
          className="rounded text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          {showEarlier ? "Hide earlier" : `Show ${earlier} earlier`}
        </button>
      )}
      {groups.map((group, g) => (
        <div key={g} hidden={g < earlier && !showEarlier} className="space-y-3">
          {group.map((t, j) => <TurnView key={j} turn={t} onOpen={onOpen} />)}
        </div>
      ))}
      {pending && <p className="text-sm text-muted-foreground" aria-live="polite">Thinking…</p>}
      {!pending && (
        <button
          type="button"
          onClick={onNew}
          className="rounded text-sm text-primary underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring"
        >
          New question
        </button>
      )}
    </section>
  );
}

function TurnView({ turn: t, onOpen }: { turn: Turn; onOpen: (chip: Chip) => void }) {
  if (t.role === "user") {
    return (
      <p className="text-lg font-semibold tracking-tight">
        <span className="font-normal text-muted-foreground">You: </span>
        {t.text}
      </p>
    );
  }
  if (t.role === "error") {
    return (
      <p role="alert" className="card px-5 py-3.5 text-sm font-medium text-clash">
        {t.text}
      </p>
    );
  }
  return (
    <div className="card px-5 py-5 sm:px-7 sm:py-6">
      <p className="text-[1.05rem] whitespace-pre-line leading-relaxed">{t.text}</p>
      {t.events.length > 0 && (
        <ul className="mt-4 flex flex-wrap gap-2" aria-label="Events in this answer">
          {t.events.map((c) => (
            <li key={`${c.id}-${c.date}`}>
              <button
                type="button"
                onClick={() => onOpen(c)}
                className="h-9 max-w-[18rem] truncate rounded-full border border-border bg-card px-3.5 text-sm font-medium hover:border-primary/50 hover:text-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                {c.title}
                <span className="text-muted-foreground">
                  {" "}
                  {c.date ? formatDay(c.date) : ""}
                  {c.start ? `, ${c.start}` : ""}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {t.proposals.length > 0 && <Cards proposals={t.proposals} />}
    </div>
  );
}

type Status = "open" | "saving" | "done" | "cancelled" | "undone";

const VERB = { create: "Add", update: "Change", delete: "Delete" } as const;
const DONE = { create: "Added", update: "Changed", delete: "Deleted" } as const;

function Cards({ proposals }: { proposals: Proposal[] }) {
  const deletes = proposals.filter((p) => p.action === "delete");
  const bulk = deletes.length >= 3;
  const singles = bulk ? proposals.filter((p) => p.action !== "delete") : proposals;
  return (
    <div className="mt-5 space-y-3">
      {singles.map((p) => (
        <Card key={p.id} proposals={[p]} />
      ))}
      {bulk && <Card proposals={deletes} />}
    </div>
  );
}

/** One card: a single change, or several deletes that need a second confirm. */
function Card({ proposals }: { proposals: Proposal[] }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState<Status>("open");
  const [asking, setAsking] = useState(false); // second confirm for bulk deletes
  const bulk = proposals.length > 1;
  const first = proposals[0];
  const title = bulk ? `Delete ${proposals.length} events` : VERB[first.action];
  const label = bulk ? `${proposals.length} events deleted` : DONE[first.action];

  async function confirm() {
    setStatus("saving");
    const undos: (() => Promise<unknown>)[] = [];
    try {
      for (const p of proposals) undos.push(await applyProposal(p));
      setStatus("done");
      toast(bulk ? `Deleted ${proposals.length} events` : `${DONE[first.action]}: ${first.summary.replace(/^\S+\s/, "")}`, {
        duration: 10_000,
        action: {
          label: "Undo",
          onClick: async () => {
            try {
              for (const u of undos.reverse()) await u();
              setStatus("undone");
              toast("Undone", { duration: 3000 });
            } catch (e) {
              toast.error(`Couldn't undo: ${(e as Error).message}`);
            } finally {
              void qc.invalidateQueries({ queryKey: ["events"] });
            }
          },
        },
      });
    } catch (e) {
      setStatus(undos.length ? "done" : "open");
      toast.error(
        undos.length
          ? `Only ${undos.length} of ${proposals.length} done: ${(e as Error).message}`
          : `Not saved: ${(e as Error).message}`,
      );
    } finally {
      setAsking(false);
      void qc.invalidateQueries({ queryKey: ["events"] });
    }
  }

  const closed = status === "cancelled" || status === "undone";
  return (
    <div
      className={`rounded-2xl border px-4 py-4 sm:px-5 ${bulk ? "border-clash/40 bg-red-50/60" : "border-border bg-background"} ${closed ? "opacity-50" : ""}`}
      aria-label={title}
    >
      <p className="text-base font-bold tracking-tight">{title}</p>
      {bulk ? (
        <ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[0.95rem] text-muted-foreground">
          {proposals.map((p) => (
            <li key={p.id}>{p.summary.replace(/^Delete\s/, "")}</li>
          ))}
        </ul>
      ) : (
        <p className="mt-1 text-[0.95rem] text-muted-foreground">{first.summary}</p>
      )}
      {status === "open" && asking && (
        <p className="mt-3 text-[0.8rem] font-medium text-clash" role="alert">
          Really delete {proposals.length} events? This also removes them from the iPhone.
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-center justify-end gap-2 [&_button]:whitespace-nowrap">
        {status === "open" && !asking && (
          <>
            <button type="button" onClick={() => setStatus("cancelled")} className="h-10 rounded-xl px-4 text-sm font-medium text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
              Cancel
            </button>
            <button
              type="button"
              onClick={() => (bulk ? setAsking(true) : confirm())}
              className={`h-10 rounded-xl px-5 text-sm font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                bulk ? "bg-clash hover:bg-clash/90" : "bg-primary hover:bg-primary/90"
              }`}
            >
              {bulk ? `Delete ${proposals.length} events` : "Confirm"}
            </button>
          </>
        )}
        {status === "open" && asking && (
          <>
            <button type="button" onClick={() => setAsking(false)} className="h-10 rounded-xl px-4 text-sm font-medium text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
              Back
            </button>
            <button type="button" onClick={confirm} className="h-10 rounded-xl bg-clash px-5 text-sm font-semibold text-white hover:bg-clash/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring">
              Yes, delete {proposals.length}
            </button>
          </>
        )}
        {status === "saving" && <span className="text-sm text-muted-foreground">Saving…</span>}
        {status === "done" && <span className="text-sm font-semibold text-primary">{label}</span>}
        {status === "cancelled" && <span className="text-sm text-muted-foreground">Cancelled</span>}
        {status === "undone" && <span className="text-sm text-muted-foreground">Undone</span>}
      </div>
    </div>
  );
}
