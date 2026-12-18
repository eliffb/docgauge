"use client";

import type { ReactNode } from "react";
import { button } from "@/components/styles";
import { tidy } from "@/lib/tidy";
import { AlertIcon, CheckIcon, FileIcon } from "./icons";
import type { Citation, Message, Model, Selection, Source } from "./types";

// [S1], [S1, S3]: the same forms as the server's parser.
const MARKER = /\[\s*(S\d+(?:\s*[,;]\s*S\d+)*)\s*\]/gi;

const PROBLEMS: Record<NonNullable<Citation["problem"]>, string> = {
  unknown_source: "the model named a source that it was not given",
  no_quote: "the model gave no quote",
  quote_too_short: "the quote is too short to check",
  quote_not_found: "the quote is not in this source",
};

const FAILURES: Record<string, string> = {
  rate_limited: "The model provider is busy. Try again in a minute.",
  model_unavailable: "The model cannot be reached right now. Try again in a minute.",
  context_too_long: "The question and its sources are too long for this model.",
  model_rejected_request:
    "The model provider refused the request. The model settings may be wrong.",
  answer_failed: "Something went wrong while answering.",
};

export function failureText(code: string | null) {
  return (code && FAILURES[code]) || FAILURES.answer_failed;
}

/** Where a source label leads: the quote's page, or the first page of the source. */
export function selectionFor(
  label: string,
  citations: Citation[],
  sources: Source[],
): Selection | null {
  const citation = citations.find((item) => item.label === label);
  const source = sources.find((item) => item.label === label);
  if (citation?.document_id && citation.filename) {
    return {
      label,
      documentId: citation.document_id,
      filename: citation.filename,
      page: citation.page ?? source?.page_start ?? 1,
      quote: citation.verified ? citation.quote : null,
      verified: citation.verified,
    };
  }
  if (!source) return null;
  return {
    label,
    documentId: source.document_id,
    filename: source.filename,
    page: source.page_start,
    quote: null,
    verified: false,
  };
}

function pages(source: Source) {
  return source.page_start === source.page_end
    ? `page ${source.page_start}`
    : `pages ${source.page_start}–${source.page_end}`;
}

/** Which source is open next to the chat, so its marker and card can show it. */
type Opened = { from: string; label: string } | null;

/** The answer text with each [S1] as a small button that shows the source. */
export function AnswerText({
  text,
  citations,
  sources,
  opened,
  onOpen,
}: {
  text: string;
  citations: Citation[];
  sources: Source[];
  opened?: string | null;
  onOpen: (selection: Selection) => void;
}) {
  text = tidy(text);
  const parts: ReactNode[] = [];
  let position = 0;
  for (const match of text.matchAll(MARKER)) {
    parts.push(text.slice(position, match.index));
    for (const label of match[1].split(/[,;]/).map((part) => part.trim().toUpperCase())) {
      const selection = selectionFor(label, citations, sources);
      const citation = citations.find((item) => item.label === label);
      const unverified = citation !== undefined && !citation.verified;
      const tone = unverified ? "bg-warning/15 text-warning" : "bg-accent/15 text-accent";
      parts.push(
        <button
          key={`${match.index}-${label}`}
          onClick={() => selection && onOpen(selection)}
          disabled={!selection}
          title={unverified ? `${label}: not verified` : `Show source ${label}`}
          className={`mx-0.5 inline-flex h-5 items-center rounded-full px-1.5 align-[0.1em] text-[0.7rem] leading-none font-semibold hover:ring-1 hover:ring-current disabled:hover:ring-0 ${tone} ${opened === label ? "ring-1 ring-current" : ""}`}
        >
          {label}
          {unverified && "?"}
        </button>,
      );
    }
    position = match.index + match[0].length;
  }
  parts.push(text.slice(position));
  return <p className="leading-7 break-words whitespace-pre-wrap">{parts}</p>;
}

export function Avatar() {
  return (
    <div
      aria-hidden="true"
      className="flex size-8 shrink-0 items-center justify-center rounded-full bg-accent text-sm font-semibold text-on-accent"
    >
      D
    </div>
  );
}

export function Answer({
  message,
  models,
  opened,
  onOpen,
  onRetry,
}: {
  message: Message;
  models: Model[];
  opened: Opened;
  onOpen: (selection: Selection, from: string) => void;
  onRetry?: () => void;
}) {
  const { status, content, found, citations, sources, usage } = message;
  const open = (selection: Selection) => onOpen(selection, message.id);
  const current = opened?.from === message.id ? opened.label : null;
  const cited = new Set(citations.map((citation) => citation.label));
  const others = sources.filter((source) => !cited.has(source.label));

  return (
    <article aria-label="Answer" className="flex gap-3">
      <Avatar />
      <div className="flex min-w-0 flex-1 flex-col gap-4 pt-0.5">
        {status === "failed" && (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-3 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-danger"
          >
            <AlertIcon />
            <span className="flex-1">{failureText(message.error_code)}</span>
            {onRetry && (
              <button onClick={onRetry} className={button.secondary}>
                Ask again
              </button>
            )}
          </div>
        )}
        {found === false ? (
          <p className="text-muted">The documents do not answer this question.</p>
        ) : (
          content && (
            <AnswerText
              text={content}
              citations={citations}
              sources={sources}
              opened={current}
              onOpen={open}
            />
          )
        )}
        {status === "stopped" && (
          <p className="text-sm text-muted">Stopped before the answer was complete.</p>
        )}
        {usage?.finish_reason === "length" && (
          <p className="text-sm text-warning">The answer was cut off at the length limit.</p>
        )}
        {citations.length > 0 && (
          <section aria-label="Sources of the answer" className="flex flex-col gap-2">
            <h3 className="text-xs font-semibold tracking-wide text-muted uppercase">Sources</h3>
            <ul className="grid gap-2 sm:grid-cols-2">
              {citations.map((citation) => (
                <li key={citation.label}>
                  <SourceCard
                    citation={citation}
                    selection={selectionFor(citation.label, citations, sources)}
                    active={current === citation.label}
                    onOpen={open}
                  />
                </li>
              ))}
            </ul>
          </section>
        )}
        {others.length > 0 && (
          <OtherSources
            sources={others}
            heading={citations.length > 0 ? "Also given to the model" : "Searched parts"}
            current={current}
            onOpen={open}
          />
        )}
        <Details message={message} models={models} />
      </div>
    </article>
  );
}

function SourceCard({
  citation,
  selection,
  active,
  onOpen,
}: {
  citation: Citation;
  selection: Selection | null;
  active: boolean;
  onOpen: (selection: Selection) => void;
}) {
  return (
    <button
      onClick={() => selection && onOpen(selection)}
      disabled={!selection}
      aria-pressed={active}
      className={`flex h-full w-full flex-col gap-1.5 rounded-lg border p-3 text-left text-sm transition-colors hover:border-accent disabled:cursor-default disabled:hover:border-line ${active ? "border-accent bg-accent/5" : "border-line"}`}
    >
      <span className="flex min-w-0 items-center gap-2">
        <span
          className={`rounded-full px-1.5 text-[0.7rem] leading-5 font-semibold ${citation.verified ? "bg-accent/15 text-accent" : "bg-warning/15 text-warning"}`}
        >
          {citation.label}
        </span>
        <FileIcon className="size-4 shrink-0 text-muted" />
        <span className="min-w-0 flex-1 truncate font-medium">
          {selection?.filename ?? "Unknown source"}
        </span>
        {selection && <span className="shrink-0 text-xs text-muted">p. {selection.page}</span>}
      </span>
      {citation.quote && (
        <span className="line-clamp-2 break-words text-muted">
          {"“"}
          {citation.quote}
          {"”"}
        </span>
      )}
      {citation.verified && citation.weak ? (
        <span className="mt-auto flex items-center gap-1 text-xs text-muted">
          <CheckIcon className="size-3.5 shrink-0" />
          Found, but only a few words: weak evidence
        </span>
      ) : citation.verified ? (
        <span className="mt-auto flex items-center gap-1 text-xs text-success">
          <CheckIcon className="size-3.5 shrink-0" />
          {citation.found_in
            ? `Quote found, in ${citation.found_in}: the model named the wrong part`
            : "Quote found in the document"}
        </span>
      ) : (
        <span className="mt-auto flex items-center gap-1 text-xs text-warning">
          <AlertIcon className="size-3.5 shrink-0" />
          Not verified: {citation.problem && PROBLEMS[citation.problem]}
        </span>
      )}
    </button>
  );
}

/** Parts the model read but did not cite. */
function OtherSources({
  sources,
  heading,
  current,
  onOpen,
}: {
  sources: Source[];
  heading: string;
  current: string | null;
  onOpen: (selection: Selection) => void;
}) {
  return (
    <section aria-label={heading} className="flex flex-wrap items-center gap-1.5 text-xs">
      <span className="mr-1 text-muted">{heading}:</span>
      {sources.map((source) => (
        <button
          key={source.label}
          onClick={() => onOpen(selectionFor(source.label, [], [source])!)}
          title={`${source.filename}, ${pages(source)}`}
          aria-pressed={current === source.label}
          className={`max-w-64 truncate rounded-full border px-2 py-0.5 hover:border-accent ${current === source.label ? "border-accent text-accent" : "border-line text-muted"}`}
        >
          {source.label} · {source.filename}, {pages(source)}
        </button>
      ))}
    </section>
  );
}

function Details({ message, models }: { message: Message; models: Model[] }) {
  const { usage, model_id, prompt_version } = message;
  if (!model_id) return null;
  const label = models.find((model) => model.id === model_id)?.label ?? model_id;
  const parts = [label];
  if (usage) parts.push(`${seconds(usage.latency_ms)} s`);
  const images = message.sources.reduce((count, source) => count + source.image_pages.length, 0);
  if (images) parts.push(images === 1 ? "1 page as image" : `${images} pages as images`);
  if (prompt_version) parts.push(`prompt ${prompt_version}`);
  return <p className="text-xs text-muted">{parts.join(" · ")}</p>;
}

function seconds(milliseconds: number) {
  return (milliseconds / 1000).toFixed(1);
}
