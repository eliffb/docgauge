import type { components } from "@/lib/api-types";

type Schemas = components["schemas"];

export type Workspace = Schemas["WorkspaceSummary"];
export type Model = Schemas["ModelSummary"];
export type Message = Schemas["MessageOut"];
export type Citation = Schemas["CitationOut"];
export type Source = Schemas["SourceOut"];
export type Conversation = Schemas["ConversationSummary"];
export type ConversationDetail = Schemas["ConversationDetail"];
export type ChatEvent =
  | Schemas["RetrievalEvent"]
  | Schemas["TokenEvent"]
  | Schemas["CitationsEvent"]
  | Schemas["DoneEvent"]
  | Schemas["ErrorEvent"];

/** A page to show next to the chat. quote is null when there is nothing checked to mark. */
export type Selection = {
  label: string;
  documentId: string;
  filename: string;
  page: number;
  quote: string | null;
  verified: boolean;
};
