import "server-only";
import { cookies, headers } from "next/headers";

const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";
const COOKIE = "docgauge_session";

/**
 * The access token stays in a cookie that JavaScript in the browser cannot read, so a script
 * injected into a page cannot steal it. Only this server sends it to the API.
 */
export async function saveToken(token: string, maxAge: number) {
  (await cookies()).set(COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE
      ? process.env.COOKIE_SECURE === "true"
      : process.env.NODE_ENV === "production",
    path: "/",
    maxAge,
  });
}

export async function removeToken() {
  (await cookies()).delete(COOKIE);
}

export async function getToken() {
  return (await cookies()).get(COOKIE)?.value;
}

/** Calls the API from this server. Adds the address of the browser for the login limit. */
export async function callApi(path: string, init: RequestInit & { duplex?: "half" } = {}) {
  const requestHeaders = new Headers(init.headers);
  // The last entry was added by the nearest proxy. Earlier ones can be made up by the caller.
  const address = (await headers()).get("x-forwarded-for")?.split(",").at(-1)?.trim();
  if (address && process.env.PROXY_SECRET) {
    requestHeaders.set("X-Client-Address", address);
    requestHeaders.set("X-Proxy-Secret", process.env.PROXY_SECRET);
  }
  return fetch(`${API_URL}${path}`, { ...init, headers: requestHeaders, cache: "no-store" });
}
