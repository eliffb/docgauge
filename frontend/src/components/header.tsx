import Link from "next/link";
import { logout } from "@/app/login/actions";
import { button } from "./styles";

export function Header({ email }: { email: string }) {
  return (
    <header className="border-b border-line">
      <div className="mx-auto flex max-w-7xl items-center gap-4 px-4 py-2">
        <Link href="/documents" className="font-semibold">
          DocGauge
        </Link>
        <span className="ml-auto truncate text-sm text-muted">{email}</span>
        <form action={logout}>
          <button className={button.secondary}>Sign out</button>
        </form>
      </div>
    </header>
  );
}
