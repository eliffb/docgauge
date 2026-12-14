"use server";

import { redirect } from "next/navigation";
import type { components } from "@/lib/api-types";
import { callApi, removeToken, saveToken } from "@/lib/session";

export type LoginState = { error?: string; email?: string };

export async function login(_: LoginState, form: FormData): Promise<LoginState> {
  const email = String(form.get("email") ?? "").trim();
  let response: Response;
  try {
    response = await callApi("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password: String(form.get("password") ?? "") }),
    });
  } catch {
    return { email, error: "The server cannot be reached. Try again." };
  }
  if (response.status === 429) {
    const minutes = Math.ceil(Number(response.headers.get("retry-after") ?? 60) / 60);
    return { email, error: `Too many failed attempts. Try again in ${minutes} min.` };
  }
  if (response.status === 401 || response.status === 422) {
    return { email, error: "Email or password is wrong." };
  }
  if (!response.ok) return { email, error: "Something went wrong. Try again." };

  const token: components["schemas"]["TokenResponse"] = await response.json();
  await saveToken(token.access_token, token.expires_in);
  redirect("/documents");
}

export async function logout() {
  await removeToken();
  redirect("/login");
}
