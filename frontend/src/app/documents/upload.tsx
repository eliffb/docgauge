"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState, type DragEvent } from "react";
import { uploadDocument } from "@/lib/api";

type Item = { id: number; name: string; progress: number; result?: string; failed?: boolean };

let nextId = 0;

export function Upload({ workspaceId, maxBytes }: { workspaceId: string; maxBytes: number }) {
  const limit = `${Math.floor(maxBytes / 1024 / 1024)} MB`;
  const queryClient = useQueryClient();
  const [items, setItems] = useState<Item[]>([]);
  const [dragging, setDragging] = useState(false);

  function change(id: number, values: Partial<Item>) {
    setItems((current) => current.map((item) => (item.id === id ? { ...item, ...values } : item)));
  }

  async function add(files: File[]) {
    const added = files.map((file) => ({ file, id: nextId++ }));
    setItems((current) => [
      ...current.filter((item) => !item.result), // finished ones make room for the new ones
      ...added.map(({ file, id }) => ({ id, name: file.name, progress: 0 })),
    ]);
    // One after another: parallel uploads would only share the same connection.
    for (const { file, id } of added) {
      // Checked here because a browser only reads the refusal after sending the whole file.
      if (file.size > maxBytes) {
        change(id, { failed: true, result: `Larger than ${limit}` });
        continue;
      }
      try {
        const { duplicate } = await uploadDocument(workspaceId, file, (progress) =>
          change(id, { progress }),
        );
        change(id, { result: duplicate ? "Already in this workspace" : "Uploaded" });
        void queryClient.invalidateQueries({ queryKey: ["documents", workspaceId] });
      } catch (error) {
        change(id, { failed: true, result: error instanceof Error ? error.message : "Failed" });
      }
    }
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    void add([...event.dataTransfer.files]);
  }

  return (
    <section>
      <label
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={`flex cursor-pointer flex-col items-center rounded-lg border-2 border-dashed p-8 text-center focus-within:border-accent ${
          dragging ? "border-accent bg-subtle" : "border-line"
        }`}
      >
        <span className="font-medium">Drop PDF files here or click to choose</span>
        <span className="text-sm text-muted">Up to {limit} each. Scanned documents work too.</span>
        <input
          type="file"
          accept="application/pdf,.pdf"
          multiple
          className="sr-only"
          onChange={(event) => {
            void add([...(event.target.files ?? [])]);
            event.target.value = ""; // so that the same file can be chosen again
          }}
        />
      </label>
      <ul aria-live="polite" className="mt-2 text-sm">
        {items.map((item) => (
          <li key={item.id} className="flex items-center gap-3 py-1">
            <span className="min-w-0 flex-1 truncate">{item.name}</span>
            {item.result ? (
              <span className={item.failed ? "text-danger" : "text-muted"}>{item.result}</span>
            ) : (
              <progress value={item.progress} aria-label={`Uploading ${item.name}`} />
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
