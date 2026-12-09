"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import type { Item } from "@/lib/calendar";

export const TZ = "Asia/Bangkok";

export type Calendar = { id: string; name: string; is_default: boolean; color: string | null };
export type NewItem = {
  kind: "event" | "task";
  title: string;
  all_day: boolean;
  start: string | null;
  end: string | null;
  rrule: string | null;
  due: string | null;
  priority: string | null;
  calendar_id: string | null;
};
type SyncResult = { changed: number; deleted: number; pushed: number; more: boolean; errors: string[] };

export function useEvents(from: string, to: string, enabled = true) {
  return useQuery({
    queryKey: ["events", from, to],
    queryFn: () => api<{ items: Item[] }>(`/api/events?from=${from}&to=${to}`).then((r) => r.items),
    enabled,
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[1] === from ? prev : undefined),
  });
}

export function useCalendars() {
  return useQuery({
    queryKey: ["calendars"],
    queryFn: () => api<{ items: Calendar[] }>("/api/calendars").then((r) => r.items),
    staleTime: 5 * 60_000,
  });
}

export function useSetDefaultCalendar() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api(`/api/calendars/${id}`, { method: "PATCH", body: JSON.stringify({ is_default: true }) }),
    onMutate: (id) => {
      qc.setQueryData<Calendar[]>(["calendars"], (cals) => cals?.map((c) => ({ ...c, is_default: c.id === id })));
    },
  });
}

/** Pull iCloud changes on open, on focus and every 2 minutes; keeps going while the server says more. */
export function useSync() {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["sync"],
    queryFn: async () => {
      let total = 0;
      for (let i = 0; i < 6; i++) {
        const r = await api<SyncResult>("/api/sync", { method: "POST" });
        total += r.changed + r.deleted + r.pushed;
        if (r.changed + r.deleted + r.pushed) await qc.invalidateQueries({ queryKey: ["events"] });
        if (!r.more) return { at: Date.now(), total, errors: r.errors };
      }
      return { at: Date.now(), total, errors: [] as string[] };
    },
    refetchInterval: 2 * 60_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    staleTime: 30_000,
    retry: (n, err) => !(err instanceof ApiError && err.status === 503) && n < 1,
  });
}

export function useCreateItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (item: NewItem) => api<Item>("/api/events", { method: "POST", body: JSON.stringify(item) }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["events"] }),
  });
}

export function useUpdateItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...patch }: { id: string } & Partial<NewItem>) =>
      api<Item>(`/api/events/${id}`, { method: "PATCH", body: JSON.stringify(patch) }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["events"] }),
  });
}

export function useDeleteItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api(`/api/events/${id}`, { method: "DELETE" }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["events"] }),
  });
}
