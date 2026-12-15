import { Header } from "@/components/header";
import { requireUser } from "@/lib/user";

export default async function SearchLayout({ children }: LayoutProps<"/search">) {
  const user = await requireUser();
  return (
    <>
      <Header email={user.email} />
      {children}
    </>
  );
}
