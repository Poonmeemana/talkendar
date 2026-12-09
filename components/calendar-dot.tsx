export function CalendarDot({ color, className = "" }: { color: string | null | undefined; className?: string }) {
  return (
    <span
      aria-hidden
      className={`inline-block size-2.5 shrink-0 rounded-full ${className}`}
      style={{ background: color ?? "var(--muted-foreground)" }}
    />
  );
}
