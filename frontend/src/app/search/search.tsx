"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { button, input } from "@/components/styles";
import { api } from "@/lib/api";
import type { components } from "@/lib/api-types";

type Workspace = components["schemas"]["WorkspaceSummary"];
type Mode = NonNullable<components["schemas"]["SearchRequest"]["mode"]>;
type Hit = components["schemas"]["SearchHit"];
type Placement = components["schemas"]["Placement"];
type Request = { workspaceId: string; query: string; mode: Mode; rerank: boolean };

const MODES: Record<Mode, string> = {
  hybrid: "Meaning and words",
  dense: "Meaning only",
  sparse: "Words only",
};

// Kept while the tab is open, so that coming back from a document shows the same results.
// Only set in the browser: on the server it would be shared by all users.
let lastRequest: Request | null = null;

export function Search({
  workspaces,
  rerankingAvailable,
}: {
  workspaces: Workspace[];
  rerankingAvailable: boolean;
}) {
  const [request, setRequest] = useState(() =>
    workspaces.some((workspace) => workspace.id === lastRequest?.workspaceId) ? lastRequest : null,
  );
  const results = useQuery({
    queryKey: ["search", request],
    enabled: request !== null,
    queryFn: async ({ signal }) => {
      const { workspaceId, query, mode, rerank } = request!;
      const { data } = await api.POST("/api/v1/workspaces/{workspace_id}/search", {
        params: { path: { workspace_id: workspaceId } },
        body: { query, mode, rerank, limit: 10 },
        signal,
      });
      return data!;
    },
    // Reranking can be slow, so the same question is not asked again on every visit.
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });

  function submit(form: FormData) {
    const next: Request = {
      workspaceId: String(form.get("workspace") ?? workspaces[0].id),
      query: String(form.get("query")).trim(),
      mode: String(form.get("mode")) as Mode,
      rerank: form.get("rerank") === "on",
    };
    if (!next.query) return;
    lastRequest = next;
    // The same question again means: search again, the documents may have changed.
    if (JSON.stringify(next) === JSON.stringify(request)) void results.refetch();
    else setRequest(next);
  }

  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Search</h1>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit(new FormData(event.currentTarget));
        }}
        className="flex flex-col gap-3"
      >
        <div className="flex gap-2">
          <input
            name="query"
            type="search"
            aria-label="Question"
            placeholder="Ask something about your documents"
            required
            maxLength={1000}
            defaultValue={request?.query}
            className={`${input} min-w-0 flex-1`}
          />
          <button disabled={results.isFetching} className={button.primary}>
            Search
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
          {workspaces.length > 1 && (
            <label className="flex items-center gap-2">
              Workspace
              <select
                name="workspace"
                defaultValue={request?.workspaceId}
                className={`${input} py-1 text-sm`}
              >
                {workspaces.map((workspace) => (
                  <option key={workspace.id} value={workspace.id}>
                    {workspace.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="flex items-center gap-2">
            Find by
            <select
              name="mode"
              defaultValue={request?.mode ?? "hybrid"}
              className={`${input} py-1 text-sm`}
            >
              {Object.entries(MODES).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <input
              name="rerank"
              type="checkbox"
              disabled={!rerankingAvailable}
              // On by default: it was the largest gain on the evaluation set (ADR 11).
              defaultChecked={rerankingAvailable && (request?.rerank ?? true)}
            />
            Rerank the best results
          </label>
          {!rerankingAvailable && (
            <span className="text-muted">Reranking is not set up on this server.</span>
          )}
        </div>
      </form>

      {results.isFetching && (
        <p role="status" className="mt-6 text-muted">
          Searching…
        </p>
      )}
      {results.isError && !results.isFetching && (
        <p role="alert" className="mt-6 text-danger">
          {results.error.message}
        </p>
      )}
      {results.data && request && (
        <Results
          hits={results.data.hits}
          notSearched={results.data.documents_not_searched}
          request={request}
        />
      )}
    </>
  );
}

function Results({
  hits,
  notSearched,
  request,
}: {
  hits: Hit[];
  notSearched: number;
  request: Request;
}) {
  return (
    <section aria-label="Results" className="mt-6">
      {notSearched > 0 && (
        <p className="mb-3 text-sm text-muted">
          {notSearched === 1
            ? "1 document was not searched: it"
            : `${notSearched} documents were not searched: they`}{" "}
          still need to be processed, failed, or were made with older settings.
        </p>
      )}
      {hits.length === 0 ? (
        <p className="text-muted">Nothing found.</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {hits.map((hit, index) => (
            <Result key={hit.chunk.chunk_id} hit={hit} position={index + 1} request={request} />
          ))}
        </ol>
      )}
    </section>
  );
}

function Result({ hit, position, request }: { hit: Hit; position: number; request: Request }) {
  const { chunk } = hit;
  const pages =
    chunk.page_start === chunk.page_end
      ? `page ${chunk.page_start}`
      : `pages ${chunk.page_start}–${chunk.page_end}`;
  const [expanded, setExpanded] = useState(false);
  const long = chunk.content.length > 400;

  return (
    <li className="rounded-lg border border-line p-4">
      <div className="flex items-baseline gap-2">
        <span className="text-sm text-muted">{position}.</span>
        <Link
          href={`/documents/${chunk.document_id}?page=${chunk.page_start}`}
          className="min-w-0 truncate font-medium text-accent hover:underline"
        >
          {chunk.filename}, {pages}
        </Link>
      </div>
      {chunk.heading_path.length > 0 && (
        <p className="mt-1 text-sm text-muted">{chunk.heading_path.join(" › ")}</p>
      )}
      <p
        className={`mt-2 break-words whitespace-pre-wrap ${long && !expanded ? "line-clamp-5" : ""}`}
      >
        {chunk.content}
      </p>
      {long && (
        <button
          onClick={() => setExpanded(!expanded)}
          className="mt-1 text-sm text-accent hover:underline"
        >
          {expanded ? "Show less" : "Show all"}
        </button>
      )}
      <Origin hit={hit} request={request} />
    </li>
  );
}

/** Where a result came from: its place and score in each step of the search. */
function Origin({ hit, request }: { hit: Hit; request: Request }) {
  const steps: [string, string, Placement | null][] = [];
  if (request.mode !== "sparse") {
    steps.push(["By meaning", "Similarity of the meanings, from -1 to 1", hit.dense]);
  }
  if (request.mode !== "dense") {
    steps.push(["By words", "How well the words of the question fit", hit.sparse]);
  }
  if (request.rerank) {
    steps.push(["Reranker", "Judgement of the second model, from 0 to 1", hit.rerank]);
  }
  return (
    <dl aria-label="How it was found" className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs">
      {steps.map(([label, explanation, placement]) => (
        <div key={label} title={explanation}>
          <dt className="inline text-muted">{label}: </dt>
          <dd className="inline">
            {placement ? `#${placement.rank} (${format(placement.score)})` : "not found"}
          </dd>
        </div>
      ))}
      {request.mode === "hybrid" && (
        <div title="Both places together. The results are sorted by this, unless reranked.">
          <dt className="inline text-muted">Combined: </dt>
          <dd className="inline">{format(hit.score)}</dd>
        </div>
      )}
    </dl>
  );
}

function format(score: number) {
  return score.toPrecision(3);
}
