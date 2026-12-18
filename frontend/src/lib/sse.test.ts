import assert from "node:assert/strict";
import { test } from "node:test";
import { readEvents } from "./sse.ts";

const STREAM =
  'data: {"type":"retrieval","sources":[]}\n\n' +
  ": ping\n\n" +
  'data: {"type":"token","text":"Kurul dokuz"}\n\n' +
  'data: {"type":"token","text":" üyedir.\\n"}\n\n' +
  'data: {"type":"done"}\n\n';

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(chunks: string[]) {
  const events = [];
  for await (const event of readEvents<Record<string, string>>(streamOf(chunks))) {
    events.push(event);
  }
  return events;
}

test("events are read however the stream is cut", async () => {
  const expected = [
    { type: "retrieval", sources: [] },
    { type: "token", text: "Kurul dokuz" },
    { type: "token", text: " üyedir.\n" },
    { type: "done" },
  ];
  assert.deepEqual(await collect([STREAM]), expected);
  for (let cut = 1; cut < STREAM.length; cut++) {
    assert.deepEqual(await collect([STREAM.slice(0, cut), STREAM.slice(cut)]), expected, `${cut}`);
  }
});

test("a letter split between two chunks stays whole", async () => {
  const bytes = new TextEncoder().encode('data: {"text":"ü"}\n\n');
  const middle = bytes.indexOf(0xc3) + 1; // inside the two bytes of "ü"
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes.slice(0, middle));
      controller.enqueue(bytes.slice(middle));
      controller.close();
    },
  });

  const events = [];
  for await (const event of readEvents(stream)) events.push(event);

  assert.deepEqual(events, [{ text: "ü" }]);
});

test("CRLF line ends and a last event without an empty line are read", async () => {
  assert.deepEqual(await collect(['data: {"a":1}\r\n\r\ndata: {"b":2}']), [{ a: 1 }, { b: 2 }]);
});

test("stopping early cancels the stream", async () => {
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      controller.enqueue(new TextEncoder().encode('data: {"type":"token"}\n\n'));
    },
    cancel() {
      cancelled = true;
    },
  });

  for await (const event of readEvents(stream)) {
    assert.deepEqual(event, { type: "token" });
    break;
  }

  assert.ok(cancelled);
});
