import { requireUser } from "@/lib/user";
import { Chat } from "./chat";

export const metadata = { title: "Chat" };

export default async function ChatPage() {
  const { workspaces } = await requireUser();
  if (workspaces.length === 0) {
    return <p className="p-4">You are not a member of any workspace yet.</p>;
  }
  return <Chat workspaces={workspaces} />;
}
