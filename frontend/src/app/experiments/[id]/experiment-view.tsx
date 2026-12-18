"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { button, input } from "@/components/styles";
import { api, ApiError } from "@/lib/api";
import type { components } from "@/lib/api-types";
import { isRunning, STATUS } from "../status";

type Share = components["schemas"]["ShareOut"];
type Run = components["schemas"]["RunOut"];
type Outcome = components["schemas"]["Outcome"];
type Metric = "supported" | "correct" | "grounded" | "abstained";

const METRICS: [Metric, string, string][] = [
  ["supported", "Supported", "right and every claim backed by a quoted source"],
  ["correct", "Correct", "the answer has every answer key"],
  ["grounded", "Grounded", "every claim backed by a quoted source"],
  ["abstained", "Abstained", "said “not found” to a question without an answer"],
];

export function ExperimentView({ id }: { id: string }) {
  const path = { experiment_id: id };
  const experiment = useQuery({
    queryKey: ["experiment", id],
    queryFn: async ({ signal }) =>
      (await api.GET("/api/v1/experiments/{experiment_id}", { params: { path }, signal })).data!,
    refetchInterval: ({ state }) => (state.data && isRunning(state.data.status) ? 5000 : false),
  });
  const cancel = useMutation({
    mutationFn: () => api.POST("/api/v1/experiments/{experiment_id}/cancel", { params: { path } }),
    onSettled: () => experiment.refetch(),
  });

  if (experiment.isPending) return <p className="p-4 text-muted">Loading…</p>;
  if (experiment.isError) {
    const missing = experiment.error instanceof ApiError && experiment.error.status === 404;
    return (
      <main className="p-4">
        <p role="alert" className="text-danger">
          {missing ? "This experiment does not exist or is not yours." : experiment.error.message}
        </p>
        <Link href="/experiments" className="mt-2 inline-block underline">
          All experiments
        </Link>
      </main>
    );
  }
  const data = experiment.data;
  const [label, color] = STATUS[data.status];
  return (
    <main className="mx-auto w-full max-w-7xl flex-1 space-y-8 p-4">
      <section>
        <Link href="/experiments" className="text-sm text-muted hover:underline">
          ← Experiments
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1">
          <h1 className="text-xl font-semibold">{data.name}</h1>
          <span className={`text-sm font-medium ${color}`}>{label}</span>
          {isRunning(data.status) && (
            <button
              onClick={() => cancel.mutate()}
              disabled={cancel.isPending}
              className={`${button.secondary} ml-auto`}
            >
              Cancel
            </button>
          )}
        </div>
        {data.description && <p className="mt-1 text-muted">{data.description}</p>}
        <p className="mt-1 text-sm text-muted">
          {data.questions} questions per run · spent ${Number(data.spent_usd).toFixed(4)}
          {data.budget_usd !== null && ` of $${Number(data.budget_usd).toFixed(2)}`} · estimated at
          most ${Number(data.estimated_usd).toFixed(4)}
        </p>
        {data.error && (
          <p role="alert" className="mt-1 text-sm text-danger">
            {data.error}
          </p>
        )}
      </section>
      <Runs runs={data.runs} questions={data.questions} />
      {data.runs.length >= 2 && <Compare id={id} runs={data.runs.map((run) => run.key)} />}
    </main>
  );
}

function Runs({ runs, questions }: { runs: Run[]; questions: number }) {
  return (
    <section>
      <h2 className="mb-2 font-semibold">Runs</h2>
      <p className="mb-3 text-sm text-muted">
        Shares with their 95% bootstrap interval. Errors count as wrong answers.
      </p>
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-sm">
          <thead className="bg-subtle text-left">
            <tr>
              <th className="px-3 py-2 font-medium">Run</th>
              <th className="px-3 py-2 font-medium">Done</th>
              {METRICS.map(([key, name, help]) => (
                <th key={key} className="px-3 py-2 font-medium" title={help}>
                  {name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {runs.map((run) => (
              <tr key={run.key}>
                <td className="px-3 py-2 font-mono text-xs">{run.key}</td>
                <td className="px-3 py-2 whitespace-nowrap">
                  {run.done} / {questions}
                  {run.errors > 0 && (
                    <span className="ml-1 text-danger">
                      ({run.errors} {run.errors === 1 ? "error" : "errors"})
                    </span>
                  )}
                </td>
                {METRICS.map(([key]) => (
                  <td key={key} className="px-3 py-2">
                    <ShareCell share={run[key]} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const percent = (value: number) => `${Math.round(value * 100)}%`;

/** The share as text, and its interval as a line on a 0-100% track with a dot at the value. */
function ShareCell({ share }: { share: Share | null }) {
  if (!share) return <span className="text-muted">–</span>;
  const text = `${percent(share.value)} (${percent(share.low)}–${percent(share.high)}) of ${share.questions}`;
  return (
    <span className="flex min-w-36 items-center gap-2" title={text}>
      <span className="w-10 text-right tabular-nums">{percent(share.value)}</span>
      <span aria-hidden className="relative h-3 w-20 rounded-sm bg-subtle">
        <span
          className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-accent"
          style={{ left: `${share.low * 100}%`, width: `${(share.high - share.low) * 100}%` }}
        />
        <span
          className="absolute top-1/2 size-2 -translate-1/2 rounded-full bg-accent ring-2 ring-background"
          style={{ left: `${share.value * 100}%` }}
        />
      </span>
      <span className="sr-only">{text}</span>
    </span>
  );
}

function Compare({ id, runs }: { id: string; runs: string[] }) {
  const [first, setFirst] = useState(runs[0]);
  const [second, setSecond] = useState(runs[1]);
  const [metric, setMetric] = useState<Metric>("correct");
  const [onlyDifferent, setOnlyDifferent] = useState(true);
  const comparison = useQuery({
    queryKey: ["comparison", id, first, second],
    enabled: first !== second,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/v1/experiments/{experiment_id}/compare", {
          params: { path: { experiment_id: id }, query: { first, second } },
          signal,
        })
      ).data!,
  });

  const runSelect = (value: string, onChange: (value: string) => void, name: string) => (
    <label className="flex items-center gap-2 text-sm">
      {name}
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${input} font-mono text-xs`}
      >
        {runs.map((run) => (
          <option key={run}>{run}</option>
        ))}
      </select>
    </label>
  );

  return (
    <section>
      <h2 className="mb-2 font-semibold">Compare two runs</h2>
      <div className="mb-4 flex flex-wrap items-center gap-4">
        {runSelect(first, setFirst, "Baseline")}
        {runSelect(second, setSecond, "Against")}
      </div>
      {first === second ? (
        <p className="text-muted">Choose two different runs.</p>
      ) : comparison.isPending ? (
        <p className="text-muted">Loading…</p>
      ) : comparison.isError ? (
        <p role="alert" className="text-danger">
          {comparison.error.message}
        </p>
      ) : (
        <>
          <ul className="mb-6 space-y-1 text-sm">
            {comparison.data.metrics.map((d) => {
              const points = (value: number) => `${value > 0 ? "+" : ""}${Math.round(value * 100)}`;
              return (
                <li key={d.metric}>
                  <span className="inline-block w-24 font-medium capitalize">{d.metric}</span>
                  {percent(d.first.value)} → {percent(d.second.value)}, {points(d.mean)} points (
                  {points(d.low)} to {points(d.high)}), better on {d.better} and worse on {d.worse}{" "}
                  of {d.questions}:{" "}
                  {d.decided ? (
                    <strong>
                      {d.mean > 0 ? "the second run is better" : "the baseline is better"}
                    </strong>
                  ) : (
                    <span className="text-muted">not decided, the interval contains zero</span>
                  )}
                </li>
              );
            })}
          </ul>
          <Questions
            questions={comparison.data.questions}
            metric={metric}
            setMetric={setMetric}
            onlyDifferent={onlyDifferent}
            setOnlyDifferent={setOnlyDifferent}
          />
        </>
      )}
    </section>
  );
}

type QuestionDiff = components["schemas"]["QuestionDiff"];

function Questions({
  questions,
  metric,
  setMetric,
  onlyDifferent,
  setOnlyDifferent,
}: {
  questions: QuestionDiff[];
  metric: Metric;
  setMetric: (metric: Metric) => void;
  onlyDifferent: boolean;
  setOnlyDifferent: (value: boolean) => void;
}) {
  const scored = questions.filter((q) => q.first[metric] !== null || q.second[metric] !== null);
  const shown = onlyDifferent ? scored.filter((q) => q.first[metric] !== q.second[metric]) : scored;
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-4 text-sm">
        <h3 className="font-semibold">Question by question</h3>
        <label className="flex items-center gap-2">
          Metric
          <select
            value={metric}
            onChange={(event) => setMetric(event.target.value as Metric)}
            className={input}
          >
            {METRICS.map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={onlyDifferent}
            onChange={(event) => setOnlyDifferent(event.target.checked)}
          />
          Only where the runs differ
        </label>
        <span className="text-muted">
          {shown.length} of {scored.length} questions
        </span>
      </div>
      {shown.length === 0 ? (
        <p className="text-muted">The two runs agree on every question for this metric.</p>
      ) : (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {shown.map((q) => (
            <li key={q.question_id} className="px-4 py-3">
              <details>
                <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1">
                  <span className="font-mono text-xs text-muted">{q.question_id}</span>
                  <span className="min-w-0 flex-1 basis-64">{q.question}</span>
                  <Mark value={q.first[metric]} run="Baseline" />
                  <Mark value={q.second[metric]} run="Against" />
                </summary>
                <div className="mt-3 space-y-3 text-sm">
                  <p>
                    <span className="text-muted">Expected: </span>
                    {q.answer ?? "No answer in the documents."}
                    <span className="ml-2 text-muted">
                      ({q.type}, {q.language})
                    </span>
                  </p>
                  <div className="grid gap-3 md:grid-cols-2">
                    <Answer title="Baseline" outcome={q.first} />
                    <Answer title="Against" outcome={q.second} />
                  </div>
                </div>
              </details>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** Right or wrong in words as well as a sign, so that it is never color alone. */
function Mark({ value, run }: { value: boolean | null; run: string }) {
  if (value === null) return <span className="w-24 text-sm text-muted">{run}: –</span>;
  return (
    <span className={`w-24 text-sm font-medium ${value ? "text-success" : "text-danger"}`}>
      {run}: {value ? "✓ yes" : "✗ no"}
    </span>
  );
}

function Answer({ title, outcome }: { title: string; outcome: Outcome }) {
  return (
    <div className="rounded-md border border-line p-3">
      <p className="mb-1 font-medium">{title}</p>
      {outcome.error ? (
        <p className="text-danger">The run failed on this question.</p>
      ) : (
        <p className="whitespace-pre-wrap">{outcome.text || <em>Not found.</em>}</p>
      )}
    </div>
  );
}
