"use client";

import { button } from "@/components/styles";

export default function ErrorPage() {
  return (
    <main className="m-auto p-6 text-center">
      <h1 className="text-xl font-semibold">The page could not be loaded</h1>
      <p className="mt-1 mb-4 text-sm text-muted">The server may be starting or unreachable.</p>
      <button onClick={() => window.location.reload()} className={button.primary}>
        Try again
      </button>
    </main>
  );
}
