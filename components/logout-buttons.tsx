"use client";

async function post(path: string) {
  await fetch(path, { method: "POST" }).catch(() => undefined);
  window.location.replace("/login");
}

export function LogoutButtons() {
  return (
    <div className="flex gap-6 text-[0.95rem]">
      <button onClick={() => post("/api/auth/logout")} className="rounded underline underline-offset-4 hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">Log out</button>
      <button
        onClick={() => {
          if (confirm("Log out on all devices? Every browser, including this one, will need the password again.")) {
            void post("/api/auth/logout-all");
          }
        }}
        className="rounded underline underline-offset-4 hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
      >
        Log out on all devices
      </button>
    </div>
  );
}
