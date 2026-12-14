"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Status } from "@/components/status";
import { button, input } from "@/components/styles";
import { api, isActive, type DocumentSummary } from "@/lib/api";
import type { components } from "@/lib/api-types";
import { Upload } from "./upload";

type Workspace = components["schemas"]["WorkspaceSummary"];

export function Documents({
  workspaces,
  maxUploadBytes,
}: {
  workspaces: Workspace[];
  maxUploadBytes: number;
}) {
  const [workspaceId, setWorkspaceId] = useState(workspaces[0].id);
  return (
    <>
      <div className="mb-4 flex items-center gap-4">
        <h1 className="text-xl font-semibold">Documents</h1>
        {workspaces.length > 1 && (
          <select
            aria-label="Workspace"
            value={workspaceId}
            onChange={(event) => setWorkspaceId(event.target.value)}
            className={`${input} ml-auto`}
          >
            {workspaces.map((workspace) => (
              <option key={workspace.id} value={workspace.id}>
                {workspace.name}
              </option>
            ))}
          </select>
        )}
      </div>
      <Upload key={workspaceId} workspaceId={workspaceId} maxBytes={maxUploadBytes} />
      <DocumentList workspaceId={workspaceId} />
    </>
  );
}

function DocumentList({ workspaceId }: { workspaceId: string }) {
  const documents = useInfiniteQuery({
    queryKey: ["documents", workspaceId],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam, signal }) => {
      const { data } = await api.GET("/api/v1/workspaces/{workspace_id}/documents", {
        params: { path: { workspace_id: workspaceId }, query: { cursor: pageParam } },
        signal,
      });
      return data!;
    },
    getNextPageParam: (page) => page.next_cursor,
    // Ask again only while something is still being processed.
    refetchInterval: ({ state }) =>
      state.data?.pages.some((page) => page.items.some((item) => isActive(item.status)))
        ? 2000
        : false,
  });

  if (documents.isPending) return <p className="mt-6 text-muted">Loading…</p>;
  if (documents.isError && !documents.data) {
    return (
      <div role="alert" className="mt-6 flex items-center gap-3 text-danger">
        {documents.error.message}
        <button onClick={() => documents.refetch()} className={button.secondary}>
          Try again
        </button>
      </div>
    );
  }
  const items = documents.data.pages.flatMap((page) => page.items);
  if (items.length === 0) {
    return <p className="mt-6 text-muted">No documents yet. Add your first PDF above.</p>;
  }
  return (
    <>
      <ul className="mt-6 divide-y divide-line rounded-lg border border-line">
        {items.map((item) => (
          <DocumentRow key={item.id} document={item} />
        ))}
      </ul>
      {documents.hasNextPage && (
        <button
          onClick={() => documents.fetchNextPage()}
          disabled={documents.isFetchingNextPage}
          className={`${button.secondary} mt-4`}
        >
          Show more
        </button>
      )}
    </>
  );
}

function DocumentRow({ document }: { document: DocumentSummary }) {
  const queryClient = useQueryClient();
  const remove = useMutation({
    mutationFn: () =>
      api.DELETE("/api/v1/documents/{document_id}", {
        params: { path: { document_id: document.id } },
      }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["documents"] }),
  });
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <Link
          href={`/documents/${document.id}`}
          className="block truncate font-medium hover:underline"
        >
          {document.filename}
        </Link>
        <span className="text-sm text-muted">
          {document.page_count !== null &&
            `${document.page_count} ${document.page_count === 1 ? "page" : "pages"} · `}
          {formatSize(document.file_size)} · {new Date(document.created_at).toLocaleDateString()}
        </span>
        {remove.isError && (
          <p role="alert" className="text-sm text-danger">
            {remove.error.message}
          </p>
        )}
      </div>
      <Status document={document} />
      <button
        onClick={() => {
          if (window.confirm(`Delete "${document.filename}" permanently?`)) remove.mutate();
        }}
        disabled={remove.isPending}
        aria-label={`Delete ${document.filename}`}
        className={button.secondary}
      >
        Delete
      </button>
    </li>
  );
}

function formatSize(bytes: number) {
  return bytes < 1024 * 1024
    ? `${Math.ceil(bytes / 1024)} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
