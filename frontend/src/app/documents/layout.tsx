import { Header } from "@/components/header";
import { requireUser } from "@/lib/user";

export default async function DocumentsLayout({ children }: LayoutProps<"/documents">) {
  const user = await requireUser();
  return (
    <>
      <Header email={user.email} />
      {children}
    </>
  );
}
