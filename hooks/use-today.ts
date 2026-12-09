"use client";

import { useSyncExternalStore } from "react";
import { todayIn } from "@/lib/calendar";
import { TZ } from "@/hooks/calendar-data";

const noop = () => () => {};

/** Today's local date in the calendar timezone; null while rendering on the server. */
export function useToday(): string | null {
  return useSyncExternalStore(noop, () => todayIn(TZ), () => null);
}
