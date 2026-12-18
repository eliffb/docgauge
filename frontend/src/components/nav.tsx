"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  ["/documents", "Documents"],
  ["/search", "Search"],
  ["/chat", "Chat"],
  ["/experiments", "Experiments"],
] as const;

export function Nav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="flex gap-1 text-sm">
      {LINKS.map(([href, label]) => {
        const current = pathname === href || pathname.startsWith(`${href}/`);
        return (
          <Link
            key={href}
            href={href}
            aria-current={current ? "page" : undefined}
            className={`rounded-md px-2 py-1 hover:bg-subtle ${current ? "font-medium" : "text-muted"}`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
