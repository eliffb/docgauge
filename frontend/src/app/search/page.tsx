import { requireUser } from "@/lib/user";
import { Search } from "./search";

export const metadata = { title: "Search" };

export default async function SearchPage() {
  const { workspaces, reranking_available } = await requireUser();
  return (
    <main className="mx-auto w-full max-w-4xl flex-1 p-4">
      {workspaces.length > 0 ? (
        <Search workspaces={workspaces} rerankingAvailable={reranking_available} />
      ) : (
        <p>You are not a member of any workspace yet.</p>
      )}
    </main>
  );
}
