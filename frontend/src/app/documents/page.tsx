import { requireUser } from "@/lib/user";
import { Documents } from "./documents";

export const metadata = { title: "Documents" };

export default async function DocumentsPage() {
  const { workspaces, max_upload_bytes } = await requireUser();
  return (
    <main className="mx-auto w-full max-w-4xl flex-1 p-4">
      {workspaces.length > 0 ? (
        <Documents workspaces={workspaces} maxUploadBytes={max_upload_bytes} />
      ) : (
        <p>You are not a member of any workspace yet.</p>
      )}
    </main>
  );
}
