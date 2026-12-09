"use client";

import { useDeferredValue, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, MessageCircleQuestion, Repeat } from "lucide-react";
import { parse } from "@/lib/parser";
import { isAsk } from "@/lib/ask";
import { addDays, conflicts, dayOf, formatTime, formatWhen, repeatText } from "@/lib/calendar";
import {
  TZ,
  useCalendars,
  useCreateItem,
  useDeleteItem,
  useEvents,
  useQuota,
  useSetDefaultCalendar,
  type NewItem,
} from "@/hooks/calendar-data";
import { CalendarDot } from "@/components/calendar-dot";

const EXAMPLES = ["dentist tmr 2pm", "meeting at 23/12 14:00", "gym every Mon Wed 7am", "pay rent by Fri !high"];

export function QuickAdd({
  onAsk,
  asking,
  upcomingTitles,
}: {
  onAsk: (question: string) => void;
  asking: boolean;
  upcomingTitles: string[];
}) {
  const [text, setText] = useState("");
  const [forced, setForced] = useState<"ask" | "event" | null>(null); // the owner overrode the guess
  const typed = useDeferredValue(text.trim());
  const quota = useQuota();
  const inputRef = useRef<HTMLInputElement>(null);
  const calendars = useCalendars();
  const setDefault = useSetDefaultCalendar();
  const create = useCreateItem();
  const remove = useDeleteItem();

  const parsed = useMemo(() => (typed ? parse(typed, { tz: TZ }) : null), [typed]);
  const mode = !typed ? null : (forced ?? (isAsk(typed, parsed, upcomingTitles) ? "ask" : "event"));
  const left = quota.data?.remaining;
  const isEvent = parsed?.kind === "event";
  const ready = !!parsed && !!parsed.title && (!isEvent || !!parsed.start);
  const calendar = calendars.data?.find((c) => c.is_default) ?? calendars.data?.[0];

  // Look up the days the new event touches, to warn about overlaps.
  const from = isEvent && parsed?.start && !parsed.allDay ? dayOf(parsed.start, TZ) : "";
  const to = from && parsed?.end ? addDays(dayOf(parsed.end, TZ), 1) : "";
  const around = useEvents(from, to, !!from && !!to);
  const clashes =
    isEvent && parsed?.start && parsed.end && !parsed.allDay && around.data
      ? conflicts({ allDay: false, start: parsed.start, end: parsed.end }, around.data)
      : [];

  function change(value: string) {
    setText(value);
    if (!value.trim()) setForced(null);
  }

  function ask() {
    if (!typed || asking || left === 0) return;
    onAsk(typed);
    change("");
  }

  function save() {
    if (!parsed || !ready || create.isPending) return;
    const item: NewItem = {
      kind: parsed.kind,
      title: parsed.title,
      all_day: parsed.allDay,
      start: parsed.start,
      end: parsed.end,
      rrule: parsed.rrule,
      due: parsed.due,
      priority: parsed.priority,
      calendar_id: isEvent ? (calendar?.id ?? null) : null,
    };
    const when = isEvent ? formatWhen({ allDay: item.all_day, start: item.start!, end: item.end! }, TZ) : formatWhen({ due: item.due }, TZ);
    create.mutate(item, {
      onSuccess: (saved) => {
        change("");
        toast(`Saved “${saved.title}”`, {
          description: saved.sync_error ? `${when}. Not on the iPhone yet: ${saved.sync_error}` : when,
          duration: 10_000,
          action: {
            label: "Undo",
            onClick: () =>
              remove.mutate(saved.id, {
                onSuccess: () => toast(`Removed “${saved.title}”`, { duration: 3000 }),
                onError: (e) => toast.error(`Couldn't undo: ${e.message}`),
              }),
          },
        });
        inputRef.current?.focus();
      },
      onError: (e) => toast.error(`Not saved: ${e.message}`),
    });
  }

  return (
    <section aria-label="Add an event or task">
      <label htmlFor="quick-add" className="sr-only">
        Type an event or task
      </label>
      <input
        id="quick-add"
        ref={inputRef}
        value={text}
        onChange={(e) => change(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (mode === "ask") ask();
            else save();
          }
          if (e.key === "Escape") change("");
        }}
        autoFocus
        autoComplete="off"
        enterKeyHint="done"
        placeholder={EXAMPLES[0]}
        className="w-full border-0 bg-transparent px-0 py-1 text-[2.5rem] leading-tight font-bold tracking-tight placeholder:font-bold placeholder:text-foreground/25 focus:outline-none sm:text-[3rem]"
      />

      {!parsed && (
        <p className="mt-2 text-[0.95rem] text-muted-foreground">
          Try <span className="font-medium text-foreground">{EXAMPLES[2]}</span> or{" "}
          <span className="font-medium text-foreground">{EXAMPLES[3]}</span>. Dates are day first: 23/12.
        </p>
      )}

      {mode === "ask" && (
        <div className="card mt-5 px-5 py-5 sm:px-7 sm:py-6" aria-live="polite">
          <p className="flex items-center gap-2 text-xl font-bold tracking-tight">
            <MessageCircleQuestion className="size-5 text-primary" aria-hidden /> Ask Talkendar
          </p>
          <p className="mt-1.5 text-[0.95rem] text-muted-foreground">
            {left === 0
              ? "No questions left today. More tomorrow."
              : left === undefined
                ? "Answers use your event titles and times, never notes."
                : `${left} question${left === 1 ? "" : "s"} left today. Answers use event titles and times, never notes.`}
          </p>
          <div className="mt-5 flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => {
                setForced("event");
                inputRef.current?.focus();
              }}
              className="rounded text-sm text-primary underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring"
            >
              Add as event instead
            </button>
            <button
              type="button"
              onClick={ask}
              disabled={asking || left === 0}
              className="h-11 rounded-xl bg-primary px-6 text-base font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {asking ? "Asking…" : "Ask"}
            </button>
          </div>
        </div>
      )}

      {parsed && mode === "event" && (
        <div className="card mt-5 px-5 py-5 sm:px-7 sm:py-6" aria-live="polite">
          <p className="text-xl leading-snug font-bold tracking-tight break-words">
            {parsed.title || <span className="text-muted-foreground">Add a name</span>}
            {parsed.kind === "task" && (
              <span className="ml-2 align-middle text-xs font-medium text-muted-foreground">
                task{parsed.priority ? `, ${parsed.priority} priority` : ""}
              </span>
            )}
          </p>

          <p className="mt-1.5 text-[1.05rem] text-muted-foreground">
            {isEvent && parsed.start && parsed.end ? (
              <span className="marker font-medium text-foreground">
                {formatWhen({ allDay: parsed.allDay, start: parsed.start, end: parsed.end }, TZ)}
              </span>
            ) : isEvent ? (
              <span className="text-muted-foreground">Add a day or time, like “fri 3pm”</span>
            ) : (
              <span className={parsed.due ? "marker font-medium text-foreground" : "text-muted-foreground"}>
                {formatWhen({ due: parsed.due }, TZ)}
              </span>
            )}
          </p>

          {parsed.rrule && (
            <p className="mt-1 flex items-center gap-1.5 text-sm text-muted-foreground">
              <Repeat className="size-3.5" aria-hidden /> {repeatText(parsed.rrule)}
            </p>
          )}

          {clashes.length > 0 && (
            <p className="mt-2.5 flex items-start gap-1.5 text-[0.8rem] font-medium text-clash">
              <AlertTriangle className="mt-px size-3.5 shrink-0" aria-hidden />
              <span>
                Overlaps{" "}
                {clashes
                  .map((c) => `${c.title} (${formatTime(c.start!, TZ)}–${formatTime(c.end!, TZ)})`)
                  .join(", ")}
              </span>
            </p>
          )}

          {isEvent && calendars.data && calendars.data.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2" role="radiogroup" aria-label="Calendar">
              {calendars.data.map((c) => {
                const on = c.id === calendar?.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => {
                      if (!on) setDefault.mutate(c.id);
                      inputRef.current?.focus();
                    }}
                    className={`flex h-10 items-center gap-2 rounded-full border px-4 text-[0.95rem] font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring ${
                      on ? "border-foreground bg-foreground text-background shadow-[var(--shadow-card)]" : "border-border bg-card hover:border-muted-foreground/50"
                    }`}
                  >
                    <CalendarDot color={c.color} />
                    {c.name}
                  </button>
                );
              })}
            </div>
          )}
          {parsed.kind === "task" && (
            <p className="mt-2.5 text-sm text-muted-foreground">Tasks stay in Talkendar; they don’t go to the iPhone.</p>
          )}

          <div className="mt-5 flex items-center justify-between gap-3">
            <span className="text-[0.8rem] text-muted-foreground sm:text-sm">
              {ready ? "Press Enter to save" : isEvent ? "Needs a day or time" : "Needs a name"}
              {" · "}
              <button
                type="button"
                onClick={() => {
                  setForced("ask");
                  inputRef.current?.focus();
                }}
                className="rounded text-primary underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring"
              >
                Ask instead
              </button>
            </span>
            <button
              type="button"
              onClick={save}
              disabled={!ready || create.isPending}
              className="h-11 shrink-0 rounded-xl bg-primary px-5 text-base font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-60 sm:px-6 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {create.isPending ? "Saving…" : "Save"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
