"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState, type RefObject } from "react";
import { input } from "@/components/styles";
import { api } from "@/lib/api";
import { readEvents } from "@/lib/sse";
import { Answer, Avatar } from "./answer";
import {
  AlertIcon,
  ChatIcon,
  CheckIcon,
  PlusIcon,
  SendIcon,
  Spinner,
  StopIcon,
  TrashIcon,
} from "./icons";
import { SourcePanel } from "./source-panel";
import type {
  ChatEvent,
  Conversation,
  ConversationDetail,
  Message,
  Model,
  Selection,
  Workspace,
} from "./types";

/**
 * An answer being written. The text is not shown while it comes: the answer appears with its
 * checked sources at once, when the server has saved it.
 */
type Live = {
  question: string;
  saved: boolean; // the question is saved and shown in the conversation
  parts: number; // how many parts of the documents the model reads
  writing: boolean; // the model has begun to answer
  failure: string | null; // the request failed before the stream began
};

type Opened = Selection & { from: string };
type Mode = "text" | "pages";

const EXAMPLES = [
  "What is this document about?",
  "Summarize the main points.",
  "Which dates and deadlines are mentioned?",
];

export function Chat({ workspaces }: { workspaces: Workspace[] }) {
  const queryClient = useQueryClient();
  const [workspaceId, setWorkspaceId] = useState(workspaces[0].id);
  // The conversation is part of the address, so a reload or a link opens it again.
  const [conversationId, setConversationId] = useState(useSearchParams().get("c"));
  const [live, setLive] = useState<Live | null>(null);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [draft, setDraft] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const controller = useRef<AbortController | null>(null);

  const models = useQuery({
    queryKey: ["models"],
    queryFn: async ({ signal }) => (await api.GET("/api/v1/models", { signal })).data!.items,
    staleTime: Infinity, // they change only with the server's settings
  });
  const conversations = useQuery({
    queryKey: ["conversations", workspaceId],
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/v1/workspaces/{workspace_id}/conversations", {
          params: { path: { workspace_id: workspaceId }, query: { limit: 50 } },
          signal,
        })
      ).data!.items,
  });
  const detail = useQuery({
    queryKey: ["conversation", conversationId],
    enabled: conversationId !== null,
    queryFn: async ({ signal }) =>
      (
        await api.GET("/api/v1/conversations/{conversation_id}", {
          params: { path: { conversation_id: conversationId! } },
          signal,
        })
      ).data!,
    // While an answer is written, the cache is filled from the stream.
    refetchOnWindowFocus: false,
  });

  function open(id: string | null) {
    controller.current?.abort();
    setConversationId(id);
    setOpened(null);
    window.history.replaceState(null, "", id ? `?c=${id}` : window.location.pathname);
    field.current?.focus();
  }

  /** Adds a saved message to the cached conversation, which the stream may have just started. */
  function addMessage(id: string, message: Message, conversation?: Conversation) {
    queryClient.setQueryData<ConversationDetail>(["conversation", id], (old) => {
      if (!old) return conversation ? { ...conversation, messages: [message] } : old;
      if (old.messages.some((item) => item.id === message.id)) return old;
      return { ...old, messages: [...old.messages, message] };
    });
  }

  async function ask(question: string, model: Model, mode: Mode = "text") {
    const abort = new AbortController();
    controller.current = abort;
    setLive({
      question,
      saved: false,
      parts: 0,
      writing: false,
      failure: null,
    });
    let id = conversationId;
    try {
      const { response } = await api.POST("/api/v1/workspaces/{workspace_id}/chat", {
        params: { path: { workspace_id: workspaceId } },
        body: { question, model_id: model.id, conversation_id: id, mode },
        parseAs: "stream",
        signal: abort.signal,
      });
      for await (const event of readEvents<ChatEvent>(response.body!)) {
        switch (event.type) {
          case "retrieval":
            id = event.conversation.id;
            addMessage(id, event.question, event.conversation);
            if (id !== conversationId) {
              setConversationId(id);
              window.history.replaceState(null, "", `?c=${id}`);
            }
            setLive((old) => old && { ...old, saved: true, parts: event.sources.length });
            break;
          case "token":
            setLive((old) => (old && !old.writing ? { ...old, writing: true } : old));
            break;
          case "citations":
            break; // the saved message that follows holds the same, with everything else
          case "done":
          case "error":
            addMessage(id!, event.message);
            setLive(null);
            break;
        }
      }
      setLive(null);
    } catch (error) {
      if (abort.signal.aborted) {
        setLive(null);
        // The server saves what was written as "stopped" a moment after the connection ends.
        if (id)
          setTimeout(() => queryClient.invalidateQueries({ queryKey: ["conversation", id] }), 1000);
      } else {
        const message = error instanceof Error ? error.message : "Something went wrong.";
        setLive((old) => old && { ...old, failure: message });
      }
    } finally {
      if (controller.current === abort) controller.current = null;
      void queryClient.invalidateQueries({ queryKey: ["conversations", workspaceId] });
    }
  }

  const messages = conversationId ? (detail.data?.messages ?? []) : [];
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = scroller.current;
    element?.scrollTo({ top: element.scrollHeight, behavior: "smooth" });
  }, [messages.length, live?.saved, live?.failure]);

  const busy = live !== null && live.failure === null;

  return (
    <div className="flex min-h-0 flex-1">
      <aside
        aria-label="Conversations"
        className="hidden w-64 shrink-0 flex-col gap-3 border-r border-line bg-subtle p-3 md:flex"
      >
        {workspaces.length > 1 && (
          <select
            aria-label="Workspace"
            value={workspaceId}
            onChange={(event) => {
              setWorkspaceId(event.target.value);
              open(null);
            }}
            className={`${input} py-1.5 text-sm`}
          >
            {workspaces.map((workspace) => (
              <option key={workspace.id} value={workspace.id}>
                {workspace.name}
              </option>
            ))}
          </select>
        )}
        <button
          onClick={() => open(null)}
          disabled={live !== null}
          className="flex items-center justify-center gap-2 rounded-lg border border-line bg-background px-3 py-2 text-sm font-medium hover:border-accent disabled:cursor-not-allowed disabled:opacity-50"
        >
          <PlusIcon />
          New conversation
        </button>
        <ConversationList
          conversations={conversations.data}
          error={conversations.error?.message}
          current={conversationId}
          disabled={live !== null}
          onOpen={open}
        />
      </aside>

      <section aria-label="Chat" className="flex min-w-0 flex-1 flex-col">
        <ChatHeader
          detail={conversationId ? detail.data : undefined}
          conversations={conversations.data}
          current={conversationId}
          disabled={live !== null}
          onOpen={open}
          onDeleted={() => {
            open(null);
            void queryClient.invalidateQueries({ queryKey: ["conversations", workspaceId] });
          }}
        />
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6">
            {detail.isError && conversationId && (
              <p role="alert" className="text-danger">
                {detail.error.message}
              </p>
            )}
            {messages.length === 0 && !live && !(conversationId && detail.isPending) && (
              <Welcome
                onPick={(text) => {
                  setDraft(text);
                  field.current?.focus();
                }}
              />
            )}
            <ol className="flex flex-col gap-6">
              {messages.map((message, index) =>
                message.role === "user" ? (
                  <li key={message.id}>
                    <Question text={message.content} />
                  </li>
                ) : (
                  <li key={message.id}>
                    <Answer
                      message={message}
                      models={models.data ?? []}
                      opened={opened}
                      onOpen={(selection, from) => setOpened({ ...selection, from })}
                      onRetry={
                        // Only for the last answer, and only when its model is there to ask.
                        index === messages.length - 1 && message.status === "failed"
                          ? () => {
                              const question = messages[index - 1]?.content;
                              const model = models.data?.find(
                                (item) => item.id === message.model_id,
                              );
                              // The same way as before: with the pages if it had them.
                              const pages = message.sources.some((s) => s.image_pages.length);
                              if (question && model)
                                void ask(question, model, pages && model.vision ? "pages" : "text");
                            }
                          : undefined
                      }
                    />
                  </li>
                ),
              )}
              {live && <LiveAnswer live={live} />}
            </ol>
          </div>
        </div>
        <div className="mx-auto w-full max-w-3xl px-4 pb-4">
          <QuestionForm
            field={field}
            draft={draft}
            onDraft={setDraft}
            models={models.data}
            modelsError={models.error?.message}
            busy={busy}
            onAsk={(question, model, mode) => void ask(question, model, mode)}
            onStop={() => controller.current?.abort()}
          />
        </div>
      </section>

      {opened && (
        <aside
          aria-label="Source page"
          className="fixed inset-0 z-20 overflow-y-auto bg-background lg:static lg:z-auto lg:w-[min(42rem,45%)] lg:shrink-0 lg:border-l lg:border-line"
        >
          <SourcePanel
            key={`${opened.from} ${opened.label}`}
            selection={opened}
            onClose={() => setOpened(null)}
          />
        </aside>
      )}
    </div>
  );
}

function Welcome({ onPick }: { onPick: (text: string) => void }) {
  return (
    <div className="flex flex-col items-center gap-4 py-12 text-center">
      <div className="flex size-12 items-center justify-center rounded-2xl bg-accent/15 text-accent">
        <ChatIcon className="size-6" />
      </div>
      <h1 className="text-2xl font-semibold">Ask your documents</h1>
      <p className="max-w-md text-muted">
        Answers come only from the documents of this workspace. Each one shows the parts it comes
        from, and whether the quote was found there; click a source to see its page.
      </p>
      <div className="flex flex-wrap justify-center gap-2">
        {EXAMPLES.map((example) => (
          <button
            key={example}
            onClick={() => onPick(example)}
            className="rounded-full border border-line px-3 py-1.5 text-sm hover:border-accent hover:text-accent"
          >
            {example}
          </button>
        ))}
      </div>
    </div>
  );
}

function day(value: string) {
  const date = new Date(value);
  const today = new Date();
  const days = Math.round(
    (new Date(today.toDateString()).getTime() - new Date(date.toDateString()).getTime()) /
      86_400_000,
  );
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return date.toLocaleDateString();
}

function ConversationList({
  conversations,
  error,
  current,
  disabled,
  onOpen,
}: {
  conversations: Conversation[] | undefined;
  error: string | undefined;
  current: string | null;
  disabled: boolean;
  onOpen: (id: string) => void;
}) {
  if (error) {
    return (
      <p role="alert" className="text-sm text-danger">
        {error}
      </p>
    );
  }
  if (!conversations) return <p className="px-2 text-sm text-muted">Loading…</p>;
  if (conversations.length === 0)
    return <p className="px-2 text-sm text-muted">No conversations yet.</p>;
  return (
    <ul className="-mx-1 flex min-h-0 flex-col gap-0.5 overflow-y-auto text-sm">
      {conversations.map((conversation) => (
        <li key={conversation.id}>
          <button
            onClick={() => onOpen(conversation.id)}
            disabled={disabled}
            aria-current={conversation.id === current ? "true" : undefined}
            className={`w-full rounded-lg px-2 py-1.5 text-left hover:bg-background disabled:cursor-not-allowed ${conversation.id === current ? "bg-background font-medium shadow-sm" : ""}`}
          >
            <span className="line-clamp-2 break-words">{conversation.title}</span>
            <span className="block text-xs font-normal text-muted">
              {day(conversation.created_at)}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function ChatHeader({
  detail,
  conversations,
  current,
  disabled,
  onOpen,
  onDeleted,
}: {
  detail: ConversationDetail | undefined;
  conversations: Conversation[] | undefined;
  current: string | null;
  disabled: boolean;
  onOpen: (id: string | null) => void;
  onDeleted: () => void;
}) {
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    if (!detail || !window.confirm("Delete this conversation?")) return;
    try {
      await api.DELETE("/api/v1/conversations/{conversation_id}", {
        params: { path: { conversation_id: detail.id } },
      });
      onDeleted();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The conversation was not deleted.");
    }
  }

  return (
    <div className="flex min-h-12 flex-wrap items-center gap-2 border-b border-line px-4 py-2">
      {/* Small screens have no list on the side. */}
      <select
        aria-label="Conversation"
        value={current ?? ""}
        disabled={disabled}
        onChange={(event) => onOpen(event.target.value || null)}
        className={`${input} max-w-full min-w-0 flex-1 py-1 text-sm md:hidden`}
      >
        <option value="">New conversation</option>
        {conversations?.map((conversation) => (
          <option key={conversation.id} value={conversation.id}>
            {conversation.title}
          </option>
        ))}
      </select>
      <h2 className="hidden min-w-0 flex-1 truncate font-medium md:block">
        {detail?.title ?? "New conversation"}
      </h2>
      {detail && (
        <button
          onClick={remove}
          disabled={disabled}
          aria-label="Delete conversation"
          title="Delete conversation"
          className="rounded-md p-1.5 text-muted hover:bg-subtle hover:text-danger disabled:cursor-not-allowed disabled:opacity-50"
        >
          <TrashIcon />
        </button>
      )}
      {error && (
        <p role="alert" className="w-full text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

function Question({ text }: { text: string }) {
  return (
    <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-accent px-4 py-2.5 break-words whitespace-pre-wrap text-on-accent">
      {text}
    </p>
  );
}

/** What happens until the answer is there, one step after the other. */
function LiveAnswer({ live }: { live: Live }) {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setElapsed((old) => old + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  const step = !live.saved ? 0 : live.writing ? 2 : 1;
  const steps = [
    "Searching the documents",
    live.saved ? `Reading ${live.parts} parts of the documents` : "Reading the parts found",
    "Writing the answer and checking its quotes",
  ];

  return (
    <>
      {!live.saved && (
        <li>
          <Question text={live.question} />
        </li>
      )}
      <li aria-busy={live.failure === null} className="flex gap-3">
        <Avatar />
        {live.failure ? (
          <p
            role="alert"
            className="flex flex-1 items-center gap-2 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-danger"
          >
            <AlertIcon />
            {live.failure}
          </p>
        ) : (
          <div className="flex flex-1 flex-col gap-2 rounded-xl border border-line p-4">
            <ol role="status" className="flex flex-col gap-2 text-sm">
              {steps.map((text, index) => (
                <li
                  key={index}
                  aria-current={index === step ? "step" : undefined}
                  className={`flex items-center gap-2 ${index > step ? "text-muted" : ""}`}
                >
                  {index < step ? (
                    <CheckIcon className="size-4 text-success" />
                  ) : index === step ? (
                    <Spinner className="size-4 text-accent" />
                  ) : (
                    <span className="mx-1 size-2 rounded-full bg-line" />
                  )}
                  {text}
                  {index === step && "…"}
                </li>
              ))}
            </ol>
            <p className="text-xs text-muted">
              {elapsed} s · The answer and its sources appear together.
            </p>
          </div>
        )}
      </li>
    </>
  );
}

function QuestionForm({
  field,
  draft,
  onDraft,
  models,
  modelsError,
  busy,
  onAsk,
  onStop,
}: {
  field: RefObject<HTMLTextAreaElement | null>;
  draft: string;
  onDraft: (text: string) => void;
  models: Model[] | undefined;
  modelsError: string | undefined;
  busy: boolean;
  onAsk: (question: string, model: Model, mode: Mode) => void;
  onStop: () => void;
}) {
  const [chosen, setChosen] = useState<string | null>(null);
  // Hosted models need a yes before the first question, once per model and page visit.
  const [allowed, setAllowed] = useState<string[]>([]);
  // Multimodal mode: the model also sees the found pages. Slower, for tables and layout.
  const [pages, setPages] = useState(false);

  if (modelsError) {
    return (
      <p role="alert" className="text-danger">
        {modelsError}
      </p>
    );
  }
  if (!models) return null;
  if (models.length === 0) {
    return (
      <p className="rounded-xl border border-line p-3 text-sm">
        No language model is set up on this server. An administrator adds one with
        DOCGAUGE_LLM_MODELS, see .env.example.
      </p>
    );
  }
  // A local model unless the user picks another: documents then stay on this machine.
  const model =
    models.find((item) => item.id === chosen) ?? models.find((item) => !item.hosted) ?? models[0];
  const blocked = model.hosted && !allowed.includes(model.id);
  const question = draft.trim();

  function submit() {
    if (!question || busy || blocked) return;
    onAsk(question, model, pages && model.vision ? "pages" : "text");
    onDraft("");
  }

  return (
    <div className="flex flex-col gap-2">
      {model.hosted && (
        <div role="note" className="rounded-xl border border-warning/50 bg-warning/10 p-3 text-sm">
          <p>
            <strong>{model.label} runs at another company.</strong> To answer, your question and the
            parts of your documents that the search finds are sent there.
          </p>
          <label className="mt-2 flex items-center gap-2">
            <input
              type="checkbox"
              checked={!blocked}
              onChange={(event) =>
                setAllowed((old) =>
                  event.target.checked
                    ? [...old, model.id]
                    : old.filter((item) => item !== model.id),
                )
              }
            />
            Send them to {model.label}
          </label>
        </div>
      )}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
        className="rounded-2xl border border-line bg-background shadow-sm focus-within:border-accent"
      >
        <textarea
          ref={field}
          name="question"
          aria-label="Question"
          placeholder="Ask about your documents"
          maxLength={2000}
          rows={1}
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            // Enter sends, Shift+Enter starts a new line.
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              submit();
            }
          }}
          className="block max-h-48 min-h-12 w-full resize-none bg-transparent px-4 pt-3 pb-1 [field-sizing:content] outline-none"
        />
        <div className="flex items-center gap-2 px-3 pb-2">
          <select
            aria-label="Model"
            value={model.id}
            onChange={(event) => setChosen(event.target.value)}
            className="max-w-56 rounded-full border border-line bg-subtle px-2.5 py-1 text-xs"
          >
            {models.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
                {item.hosted ? " (hosted)" : ""}
              </option>
            ))}
          </select>
          {model.vision && (
            <label
              title="The model also gets images of the found pages: better for tables and charts, but slower"
              className="flex items-center gap-1.5 text-xs"
            >
              <input
                type="checkbox"
                checked={pages}
                onChange={(event) => setPages(event.target.checked)}
              />
              Show the pages
            </label>
          )}
          <span className="hidden text-xs text-muted sm:inline">
            Enter to send, Shift+Enter for a new line
          </span>
          {/* Separate keys: one element switching from Stop to Ask during the click would send
              the form. */}
          {busy ? (
            <button
              key="stop"
              type="button"
              onClick={onStop}
              aria-label="Stop"
              title="Stop"
              className="ml-auto flex size-9 items-center justify-center rounded-full border border-line hover:bg-subtle"
            >
              <StopIcon className="size-3.5" />
            </button>
          ) : (
            <button
              key="ask"
              disabled={blocked || !question}
              aria-label="Ask"
              title="Ask"
              className="ml-auto flex size-9 items-center justify-center rounded-full bg-accent text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <SendIcon />
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
