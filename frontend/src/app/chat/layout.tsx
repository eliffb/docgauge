import { Header } from "@/components/header";
import { requireUser } from "@/lib/user";

export default async function ChatLayout({ children }: LayoutProps<"/chat">) {
  const user = await requireUser();
  // The page fills the window: the messages scroll, the question field stays at the bottom.
  return (
    <div className="flex h-dvh flex-col">
      <Header email={user.email} />
      <main className="flex min-h-0 flex-1 flex-col">{children}</main>
    </div>
  );
}
