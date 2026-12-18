/**
 * Reads Server-Sent Events whose data is JSON.
 *
 * The browser's EventSource only makes GET requests, and a question is sent with POST, so the
 * stream is read from a fetch response instead. Comments such as ": ping" are skipped.
 */
export async function* readEvents<T>(body: ReadableStream<Uint8Array>): AsyncGenerator<T> {
  const reader = body.getReader();
  const decoder = new TextDecoder(); // keeps a letter whose bytes arrive in two chunks
  let buffer = "";
  let finished = false;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // An event ends with an empty line.
      for (let end = buffer.search(/\r?\n\r?\n/); end >= 0; end = buffer.search(/\r?\n\r?\n/)) {
        const data = dataOf(buffer.slice(0, end));
        buffer = buffer.slice(end).replace(/^\r?\n\r?\n/, "");
        if (data !== null) yield JSON.parse(data) as T;
      }
    }
    finished = true;
    const data = dataOf(buffer + decoder.decode());
    if (data !== null) yield JSON.parse(data) as T;
  } finally {
    // Stopped early by the caller: tell the server that nobody reads any more.
    if (!finished) await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

function dataOf(block: string): string | null {
  const lines = block
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice("data:".length).replace(/^ /, ""));
  return lines.length > 0 ? lines.join("\n") : null;
}
