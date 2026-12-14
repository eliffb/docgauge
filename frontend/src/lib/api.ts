import createClient from "openapi-fetch";
import type { components, paths } from "./api-types";

export type DocumentSummary = components["schemas"]["DocumentSummary"];
export type DocumentStatus = DocumentSummary["status"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Turns an error response into an exception. An expired session leads to the login page. */
export function toError(status: number, body: unknown): ApiError {
  // A full page load on purpose: it also drops everything that was loaded for this user.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  if (status === 401) window.location.assign("/login");
  const detail =
    typeof body === "object" && body !== null && "detail" in body ? body.detail : undefined;
  return new ApiError(status, typeof detail === "string" ? detail : "Something went wrong.");
}

/** Typed by the API schema: a wrong path, parameter or field does not compile. */
export const api = createClient<paths>({ baseUrl: "/" });
api.use({
  async onResponse({ response }) {
    if (!response.ok) {
      throw toError(response.status, await response.json().catch(() => undefined));
    }
  },
});

/** Wrong requests stay wrong; only connection and server problems are worth another try. */
export function shouldRetry(count: number, error: Error) {
  return count < 3 && !(error instanceof ApiError && error.status >= 400 && error.status < 500);
}

export function isActive(status: DocumentStatus) {
  return status === "uploaded" || status === "processing";
}

/** fetch cannot report upload progress, XMLHttpRequest can. */
export function uploadDocument(
  workspaceId: string,
  file: File,
  onProgress: (fraction: number) => void,
): Promise<components["schemas"]["UploadResponse"]> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api/v1/workspaces/${workspaceId}/documents`);
    request.responseType = "json";
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    request.onload = () => {
      if (request.status < 300) resolve(request.response);
      else reject(toError(request.status, request.response));
    };
    request.onerror = () => reject(new ApiError(0, "The connection was lost."));
    const form = new FormData();
    form.append("file", file);
    request.send(form);
  });
}
