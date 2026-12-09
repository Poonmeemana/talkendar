import { LoginForm } from "@/components/login-form";

export const metadata = { title: "Log in · Talkendar" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center p-8">
      <h1 className="text-2xl font-semibold">Talkendar</h1>
      <p className="mt-1 text-sm text-neutral-600">Enter your password to continue.</p>
      <LoginForm />
    </main>
  );
}
