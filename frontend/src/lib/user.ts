import "server-only";
import { redirect } from "next/navigation";
import type { components } from "./api-types";
import { callApi, getToken } from "./session";

/** The signed-in user. Sends everybody else to the login page. */
export async function requireUser(): Promise<components["schemas"]["MeResponse"]> {
  const token = await getToken();
  if (!token) redirect("/login");
  const response = await callApi("/api/v1/me", { headers: { Authorization: `Bearer ${token}` } });
  if (response.status === 401) redirect("/login");
  if (!response.ok) throw new Error(`The API answered ${response.status}`);
  return response.json();
}
