"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Markdown } from "@/components/markdown";
import { Status } from "@/components/status";
import { button, input } from "@/components/styles";
import { api, ApiError, isActive } from "@/lib/api";

// pdf.js needs a browser, so it is not rendered on the server.
const PdfPage = dynamic(() => import("@/components/pdf-page"), { ssr: false });

const METHODS = {
  native: "Text from the PDF",
  ocr: "Read with OCR, may contain mistakes",
  none: "No text found on this page",
};

export function DocumentView({ id }: { id: string }) {
  const path = { document_id: id };
  const document = useQuery({
    queryKey: ["document", id],
    queryFn: async ({ signal }) =>
      (await api.GET("/api/v1/documents/{document_id}", { params: { path }, signal })).data!,
    refetchInterval: ({ state }) => (state.data && isActive(state.data.status) ? 2000 : false),
  });
  const process = useMutation({
    mutationFn: () => api.POST("/api/v1/documents/{document_id}/process", { params: { path } }),
    onSettled: () => document.refetch(),
  });

  if (document.isPending) return <p className="p-4 text-muted">Loading…</p>;
  if (document.isError && !document.data) {
    const missing =
      document.error instanceof ApiError && [404, 422].includes(document.error.status);
    return (
      <main className="p-4">
        <p role="alert">{missing ? "This document does not exist." : document.error.message}</p>
        <Link href="/documents" className="text-accent underline">
          Back to documents
        </Link>
      </main>
    );
  }

  const { filename, status, page_count, latest_job, outdated } = document.data;
  return (
    <main className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Link href="/documents" className="text-sm text-accent hover:underline">
          ← Documents
        </Link>
        <h1 className="min-w-0 truncate text-lg font-semibold">{filename}</h1>
        <Status document={document.data} />
        {(status === "failed" || outdated) && (
          <button
            onClick={() => process.mutate()}
            disabled={process.isPending}
            className={button.secondary}
          >
            Process again
          </button>
        )}
      </div>
      {outdated && (
        <p className="text-sm text-muted">This text was made with older processing settings.</p>
      )}
      {status === "failed" && (
        <p role="alert" className="text-danger">
          {latest_job?.error_message ?? "Processing failed."}
        </p>
      )}
      {process.isError && (
        <p role="alert" className="text-danger">
          {process.error.message}
        </p>
      )}
      {page_count !== null ? (
        <Pages id={id} count={page_count} version={`${latest_job?.id} ${status}`} />
      ) : (
        isActive(status) && <p className="text-muted">The text appears here when it is ready.</p>
      )}
    </main>
  );
}

/** A new version means that the texts may have changed. */
function Pages({ id, count, version }: { id: string; count: number; version: string }) {
  // The page is part of the address, so a link can point to it.
  const requested = Number(useSearchParams().get("page"));
  const clamp = (value: number) => Math.min(Math.max(Math.round(value) || 1, 1), count);
  const page = clamp(requested);
  const show = (next: number) => window.history.replaceState(null, "", `?page=${clamp(next)}`);

  const text = useQuery({
    queryKey: ["page", id, version, page],
    queryFn: async ({ signal }) => {
      const { data } = await api.GET("/api/v1/documents/{document_id}/pages", {
        params: { path: { document_id: id }, query: { from_page: page, limit: 1 } },
        signal,
      });
      return data!.items.find((item) => item.page_number === page) ?? null;
    },
  });

  // Search and models work with the source, so it can be looked at as well.
  const [showSource, setShowSource] = useState(false);
  const markdown = text.data?.format === "markdown";

  return (
    <>
      <nav aria-label="Pages" className="flex items-center gap-2 text-sm">
        <button onClick={() => show(page - 1)} disabled={page <= 1} className={button.secondary}>
          Previous
        </button>
        <form
          key={page}
          onSubmit={(event) => {
            event.preventDefault();
            show(Number(new FormData(event.currentTarget).get("page")));
          }}
        >
          <label>
            Page{" "}
            <input
              name="page"
              type="number"
              min={1}
              max={count}
              defaultValue={page}
              className={`${input} w-20 py-1`}
            />{" "}
            of {count}
          </label>
        </form>
        <button
          onClick={() => show(page + 1)}
          disabled={page >= count}
          className={button.secondary}
        >
          Next
        </button>
      </nav>
      <div className="grid flex-1 gap-4 lg:grid-cols-2">
        <section aria-label="Original page" className="min-w-0 rounded-lg border border-line p-2">
          <PdfPage url={`/api/v1/documents/${id}/file`} page={page} />
        </section>
        <section aria-label="Extracted text" className="min-w-0 rounded-lg border border-line p-4">
          {text.isPending && <p className="text-muted">Loading…</p>}
          {text.isError && (
            <p role="alert" className="text-danger">
              {text.error.message}
            </p>
          )}
          {text.data && (
            <>
              <div className="mb-3 flex items-center gap-3 text-sm text-muted">
                {METHODS[text.data.extraction_method]}
                {markdown && (
                  <button
                    onClick={() => setShowSource(!showSource)}
                    className={`${button.secondary} ml-auto`}
                  >
                    {showSource ? "Show formatted" : "Show source"}
                  </button>
                )}
              </div>
              {markdown && !showSource ? (
                <Markdown text={text.data.extracted_text} />
              ) : (
                <p className="break-words whitespace-pre-wrap">{text.data.extracted_text}</p>
              )}
            </>
          )}
        </section>
      </div>
    </>
  );
}
