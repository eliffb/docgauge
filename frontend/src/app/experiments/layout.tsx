import { Header } from "@/components/header";
import { requireUser } from "@/lib/user";

export default async function ExperimentsLayout({ children }: LayoutProps<"/experiments">) {
  const user = await requireUser();
  return (
    <>
      <Header email={user.email} />
      {children}
    </>
  );
}
