import { LoginForm } from "./form";

export const metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center p-6">
      <h1 className="text-2xl font-semibold">DocGauge</h1>
      <p className="mt-1 mb-6 text-sm text-muted">Sign in to your documents.</p>
      <LoginForm />
    </main>
  );
}
