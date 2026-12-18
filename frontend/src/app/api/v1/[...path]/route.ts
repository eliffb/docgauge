import { callApi, getToken } from "@/lib/session";

/** Passes requests of the browser on to the API and adds the access token from the cookie. */

const REQUEST_HEADERS = ["accept", "content-type", "content-length", "range", "if-range"];
const RESPONSE_HEADERS = [
  "accept-ranges",
  "cache-control",
  "content-disposition",
  "content-length",
  "content-range",
  "content-type",
  "etag",
  "last-modified",
  "retry-after",
  "x-content-type-options",
];

function copyHeaders(from: Headers, names: string[]) {
  const result = new Headers();
  for (const name of names) {
    const value = from.get(name);
    if (value !== null) result.set(name, value);
  }
  return result;
}

function problem(status: number, code: string, detail: string) {
  return Response.json(
    { type: "about:blank", status, code, detail },
    { status, headers: { "Content-Type": "application/problem+json" } },
  );
}

async function forward(request: Request, context: RouteContext<"/api/v1/[...path]">) {
  // The cookie is sent automatically, so make sure that the request comes from our own pages.
  const site = request.headers.get("sec-fetch-site");
  if (request.method !== "GET" && site !== null && site !== "same-origin") {
    return problem(403, "cross_site_request", "This request came from another website.");
  }
  const token = await getToken();
  if (!token) return problem(401, "unauthorized", "Please sign in.");

  const { path } = await context.params;
  if (path.some((part) => part === "." || part === "..")) {
    return problem(404, "not_found", "Not found.");
  }
  const target = `/api/v1/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;
  const headers = copyHeaders(request.headers, REQUEST_HEADERS);
  headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await callApi(target, {
      method: request.method,
      headers,
      body: request.body, // a stream: large files never sit in memory as a whole
      duplex: request.body ? "half" : undefined,
      signal: request.signal,
      redirect: "manual",
    });
  } catch {
    return problem(502, "api_unreachable", "The server cannot be reached. Try again.");
  }
  const responseHeaders = copyHeaders(response.headers, RESPONSE_HEADERS);
  if (responseHeaders.get("content-type")?.startsWith("text/event-stream")) {
    // A compressing server or proxy would hold the events back until it has a block full.
    responseHeaders.set("Cache-Control", "no-cache, no-transform");
    responseHeaders.set("X-Accel-Buffering", "no");
  }
  return new Response(response.body, { status: response.status, headers: responseHeaders });
}

export { forward as DELETE, forward as GET, forward as POST };
