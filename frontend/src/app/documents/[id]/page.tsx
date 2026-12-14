import { DocumentView } from "./document-view";

export const metadata = { title: "Document" };

export default async function DocumentPage({ params }: PageProps<"/documents/[id]">) {
  const { id } = await params;
  return <DocumentView id={id} />;
}
