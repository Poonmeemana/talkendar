import { CalendarDays } from "lucide-react";
import { LoginForm } from "@/components/login-form";

export const metadata = { title: "Log in · Talkendar" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-md flex-col justify-center px-5 py-10">
      <div className="card px-6 py-8 sm:px-8 sm:py-10">
        <h1 className="flex items-center gap-2.5 text-[2rem] leading-tight font-bold tracking-tight">
          <CalendarDays className="size-8 text-primary" strokeWidth={2.25} aria-hidden />
          Talkendar
        </h1>
        <p className="mt-2 text-[1.05rem] text-muted-foreground">Enter your password to continue.</p>
        <LoginForm />
      </div>
    </main>
  );
}
