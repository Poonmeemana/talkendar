"use client";

import { useMemo, useState } from "react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { CalendarDot } from "@/components/calendar-dot";
import { parse } from "@/lib/parser";
import { formatWhen, itemWhen, repeatText, type Item } from "@/lib/calendar";
import { TZ, useDeleteItem, useUpdateItem, type Calendar } from "@/hooks/calendar-data";

export function ItemDialog({ item, calendars, onClose }: { item: Item | null; calendars: Calendar[]; onClose: () => void }) {
  return (
    <Dialog open={!!item} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-md bg-card">
        {item && <ItemForm key={`${item.id}-${item.start}`} item={item} calendars={calendars} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function ItemForm({ item, calendars, onClose }: { item: Item; calendars: Calendar[]; onClose: () => void }) {
  const [title, setTitle] = useState(item.title);
  const [when, setWhen] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const update = useUpdateItem();
  const remove = useDeleteItem();
  const calendar = calendars.find((c) => c.id === item.calendar_id);
  const blocked = item.edit_blocked;
  const canRetime = !item.recurring && !blocked;

  // Reuse the quick-add parser for the new time: "fri 3pm", "25/12", "by Mon".
  const moved = useMemo(() => {
    if (!when.trim()) return null;
    const p = parse(`x ${when}`, { tz: TZ });
    if (item.kind === "event") return p.start && p.end ? { all_day: p.allDay, start: p.start, end: p.end } : undefined;
    return p.due ? { due: p.due } : undefined;
  }, [when, item.kind]);

  function save() {
    const patch: Record<string, unknown> = {};
    if (title.trim() && title.trim() !== item.title) patch.title = title.trim();
    if (moved) Object.assign(patch, moved);
    if (Object.keys(patch).length === 0) return onClose();
    update.mutate(
      { id: item.id, ...patch },
      {
        onSuccess: (saved) => {
          toast(`Saved “${saved.title}”`, saved.sync_error ? { description: `Not on the iPhone yet: ${saved.sync_error}` } : {});
          onClose();
        },
        onError: (e) => toast.error(`Not saved: ${e.message}`),
      },
    );
  }

  function del() {
    remove.mutate(item.id, {
      onSuccess: () => {
        toast(`Deleted “${item.title}”`);
        onClose();
      },
      onError: (e) => toast.error(`Not deleted: ${e.message}`),
    });
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
      className="space-y-4"
    >
      <DialogHeader>
        <DialogTitle className="sr-only">{item.kind === "task" ? "Task" : "Event"}</DialogTitle>
        <DialogDescription className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
          <span className="marker text-foreground">{formatWhen(itemWhen(item), TZ)}</span>
          {calendar && (
            <span className="flex items-center gap-1.5">
              <CalendarDot color={calendar.color} /> {calendar.name}
            </span>
          )}
          {item.kind === "task" && <span>Task, stays in Talkendar</span>}
        </DialogDescription>
      </DialogHeader>

      {item.rrule && <p className="text-sm text-muted-foreground">{repeatText(item.rrule)}</p>}
      {blocked && <p className="rounded-md bg-muted px-3 py-2 text-sm">This event {blocked}.</p>}

      <div>
        <label htmlFor="item-title" className="text-sm font-medium">
          Name
        </label>
        <input
          id="item-title"
          value={title}
          disabled={!!blocked}
          onChange={(e) => setTitle(e.target.value)}
          className="mt-1 w-full border-0 border-b-2 border-foreground bg-transparent px-0 py-1 text-xl font-semibold focus:border-ring focus:outline-none disabled:opacity-60"
        />
      </div>

      {canRetime ? (
        <div>
          <label htmlFor="item-when" className="text-sm font-medium">
            {item.kind === "task" ? "New due date" : "Move to"}
          </label>
          <input
            id="item-when"
            value={when}
            onChange={(e) => setWhen(e.target.value)}
            placeholder={item.kind === "task" ? "by mon" : "fri 3pm"}
            autoComplete="off"
            className="mt-1 w-full border-0 border-b border-input bg-transparent px-0 py-1 focus:border-ring focus:outline-none"
          />
          <p className="mt-1 min-h-5 text-sm">
            {moved === undefined && <span className="text-clash">Couldn’t read that time</span>}
            {moved && (
              <span className="marker">
                {formatWhen("due" in moved ? { due: moved.due ?? null } : { allDay: moved.all_day, start: moved.start, end: moved.end }, TZ)}
              </span>
            )}
          </p>
        </div>
      ) : (
        item.recurring &&
        !blocked && <p className="text-sm text-muted-foreground">To change when a repeating event happens, use the iPhone for now. Renaming changes every repeat.</p>
      )}

      <div className="flex items-center justify-between gap-3 pt-1">
        {confirmDelete ? (
          <button
            type="button"
            onClick={del}
            disabled={remove.isPending}
            className="h-9 rounded-md bg-clash px-3 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            {item.recurring ? "Delete every repeat" : "Delete for good"}
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setConfirmDelete(true)}
            className="h-9 rounded-md px-1 text-sm font-medium text-clash underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
          >
            Delete
          </button>
        )}
        <div className="flex gap-2">
          <button
            type="button"
            onClick={onClose}
            className="h-9 rounded-md px-3 text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={!!blocked || update.isPending || moved === undefined || !title.trim()}
            className="h-9 rounded-md bg-foreground px-4 text-sm font-medium text-background disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
          >
            {update.isPending ? "Saving…" : "Save changes"}
          </button>
        </div>
      </div>
    </form>
  );
}
