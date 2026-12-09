import { LogoutButtons } from "@/components/logout-buttons";

export default function Home() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-semibold">Talkendar</h1>
        <LogoutButtons />
      </div>
      <p className="mt-2 text-neutral-600">Phase 0: foundation. The calendar UI comes later.</p>
    </main>
  );
}
