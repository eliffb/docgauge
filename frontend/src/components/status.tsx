import type { DocumentStatus, DocumentSummary } from "@/lib/api";

const LABELS: Record<DocumentStatus, [string, string]> = {
  uploaded: ["Waiting", "text-muted"],
  processing: ["Processing…", "text-accent"],
  ready: ["Ready", "text-success"],
  failed: ["Failed", "text-danger"],
};

export function Status({ document }: { document: Pick<DocumentSummary, "status" | "progress"> }) {
  const { status, progress } = document;
  const [label, color] = LABELS[status];
  if (status === "processing" && progress) {
    const { stage, pages_done, pages_total } = progress;
    if (stage === "embedding") {
      return <span className={`text-sm font-medium ${color}`}>Preparing for search…</span>;
    }
    return (
      <span className={`flex items-center gap-2 text-sm font-medium ${color}`}>
        <progress value={pages_done} max={pages_total} aria-hidden className="w-24" />
        {pages_done} of {pages_total} pages
      </span>
    );
  }
  return <span className={`text-sm font-medium ${color}`}>{label}</span>;
}
