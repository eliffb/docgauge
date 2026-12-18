"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useState } from "react";
import { AlertIcon, CheckIcon, CloseIcon, ExternalIcon, FileIcon } from "./icons";
import type { Selection } from "./types";

// pdf.js needs a browser, so it is not rendered on the server.
const PdfPage = dynamic(() => import("@/components/pdf-page"), { ssr: false });

/** The page of a source, with its quote marked. Give it a new key for each selection. */
export function SourcePanel({ selection, onClose }: { selection: Selection; onClose: () => void }) {
  // null until the page text is read: then it is known whether the quote could be marked.
  const [marked, setMarked] = useState<boolean | null>(null);
  const { label, documentId, filename, page, quote, verified } = selection;

  return (
    <section aria-label="Source" className="flex flex-col">
      <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-line bg-background px-4 py-2">
        <span className="rounded-full bg-accent/15 px-1.5 text-[0.7rem] leading-5 font-semibold text-accent">
          {label}
        </span>
        <FileIcon className="size-4 shrink-0 text-muted" />
        <h2 className="min-w-0 flex-1 truncate text-sm font-medium" title={filename}>
          {filename}
          <span className="font-normal text-muted"> · page {page}</span>
        </h2>
        <Link
          href={`/documents/${documentId}?page=${page}`}
          title="Open document"
          className="flex items-center gap-1 rounded-md px-2 py-1 text-sm text-accent hover:bg-subtle"
        >
          <ExternalIcon />
          <span className="hidden sm:inline">Open document</span>
        </Link>
        <button
          onClick={onClose}
          aria-label="Close"
          title="Close"
          className="rounded-md p-1.5 text-muted hover:bg-subtle hover:text-foreground"
        >
          <CloseIcon />
        </button>
      </div>
      <div className="flex flex-col gap-3 p-4">
        {quote && (
          <figure className="rounded-lg border-l-4 border-warning bg-warning/10 px-3 py-2 text-sm">
            <blockquote className="break-words">
              {"“"}
              {quote}
              {"”"}
            </blockquote>
            <figcaption className="mt-1 flex items-center gap-1 text-xs text-success">
              <CheckIcon className="size-3.5" />
              Found on this page, marked in yellow
            </figcaption>
          </figure>
        )}
        {!verified && (
          <p className="flex items-center gap-2 text-sm text-muted">
            <AlertIcon className="size-4 shrink-0 text-warning" />
            The model&apos;s quote was not found in this source, so nothing is marked.
          </p>
        )}
        {quote && marked === false && (
          <p className="text-sm text-muted">
            The quote cannot be marked on the image of this page, for example because the page was
            scanned. The document view shows the text read from it.
          </p>
        )}
        <div className="overflow-hidden rounded-lg border border-line shadow-sm">
          <PdfPage
            url={`/api/v1/documents/${documentId}/file`}
            page={page}
            quote={quote}
            onQuote={setMarked}
          />
        </div>
      </div>
    </section>
  );
}
