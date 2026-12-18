"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { button, input } from "@/components/styles";
import { api } from "@/lib/api";
import type { components } from "@/lib/api-types";
import { isRunning, STATUS } from "./status";

type Workspace = components["schemas"]["WorkspaceSummary"];

export function Experiments({ workspaces }: { workspaces: Workspace[] }) {
  const [workspaceId, setWorkspaceId] = useState(workspaces[0].id);
  const experiments = useQuery({
    queryKey: ["experiments", workspaceId],
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/v1/workspaces/{workspace_id}/experiments", {
          params: { path: { workspace_id: workspaceId } },
          signal,
        })
      ).data!,
    refetchInterval: ({ state }) =>
      state.data?.items.some((item) => isRunning(item.status)) ? 5000 : false,
  });

  return (
    <>
      <div className="mb-4 flex items-center gap-4">
        <h1 className="text-xl font-semibold">Experiments</h1>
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
      {experiments.isPending ? (
        <p className="text-muted">Loading…</p>
      ) : experiments.isError ? (
        <div role="alert" className="flex items-center gap-3 text-danger">
          {experiments.error.message}
          <button onClick={() => experiments.refetch()} className={button.secondary}>
            Try again
          </button>
        </div>
      ) : experiments.data.items.length === 0 ? (
        <p className="text-muted">
          No experiments in this workspace yet. They are started through the API or the command
          line; see datasets/README.md.
        </p>
      ) : (
        <ul className="divide-y divide-line rounded-lg border border-line">
          {experiments.data.items.map((experiment) => {
            const [label, color] = STATUS[experiment.status];
            return (
              <li key={experiment.id} className="flex flex-wrap items-center gap-x-4 px-4 py-3">
                <div className="min-w-0 flex-1 basis-64">
                  <Link
                    href={`/experiments/${experiment.id}`}
                    className="block truncate font-medium hover:underline"
                  >
                    {experiment.name}
                  </Link>
                  <span className="text-sm text-muted">
                    {experiment.dataset} · {experiment.runs.length}{" "}
                    {experiment.runs.length === 1 ? "run" : "runs"} · $
                    {Number(experiment.spent_usd).toFixed(2)} ·{" "}
                    {new Date(experiment.created_at).toLocaleDateString()}
                  </span>
                </div>
                <span className={`text-sm font-medium ${color}`}>{label}</span>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}
