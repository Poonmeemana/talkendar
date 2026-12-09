"use client";

async function post(path: string) {
  await fetch(path, { method: "POST" }).catch(() => undefined);
  window.location.replace("/login");
}

export function LogoutButtons() {
  return (
    <div className="flex gap-3 text-sm">
      <button onClick={() => post("/api/auth/logout")} className="underline">Log out</button>
      <button
        onClick={() => {
          if (confirm("Log out on all devices? Every browser, including this one, will need the password again.")) {
            void post("/api/auth/logout-all");
          }
        }}
        className="underline"
      >
        Log out on all devices
      </button>
    </div>
  );
}
