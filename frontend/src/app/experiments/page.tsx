import { requireUser } from "@/lib/user";
import { Experiments } from "./experiments";

export const metadata = { title: "Experiments" };

export default async function ExperimentsPage() {
  const { workspaces } = await requireUser();
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 p-4">
      {workspaces.length > 0 ? (
        <Experiments workspaces={workspaces} />
      ) : (
        <p>You are not a member of any workspace yet.</p>
      )}
    </main>
  );
}
