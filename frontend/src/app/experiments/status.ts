import type { components } from "@/lib/api-types";

export type ExperimentStatus = components["schemas"]["ExperimentSummary"]["status"];

export const STATUS: Record<ExperimentStatus, [string, string]> = {
  queued: ["Queued", "text-muted"],
  running: ["Running…", "text-accent"],
  completed: ["Completed", "text-success"],
  failed: ["Failed", "text-danger"],
  cancelled: ["Cancelled", "text-muted"],
  over_budget: ["Stopped at the budget", "text-warning"],
};

export function isRunning(status: ExperimentStatus) {
  return status === "queued" || status === "running";
}
