// Calls to the Askwell API. The workspace id goes in the X-Workspace-Id header only,
// never in a request URL, so it stays out of server logs.

export type State = "new" | "checked" | "confirmed";

export interface Problem {
  level: "error" | "warning";
  code: string;
  file: string;
  row: number | null;
  column: string | null;
  message: string;
  fix: string;
}

export interface FileReport {
  name: string;
  table: string | null;
  ok: boolean;
  rows: number;
  columns: number;
  errors: number;
  warnings: number;
  problems: Problem[];
  more: number;
  more_text: string | null;
}

export interface Status {
  id: string;
  state: State;
  time_zone: string;
  created_at: string;
  expires_at: string;
  files: { name: string; bytes: number }[];
  check: { ok: boolean; files: FileReport[] } | null;
}

export interface Field {
  key: string;
  name: string;
  header: string;
  type: string;
  hidden: boolean;
  is_key: boolean;
  auto_hidden: boolean;
  description: string;
  values: string[];
  share_values: boolean;
  link: string | null;
}

export interface FieldEdit {
  hidden?: boolean;
  description?: string;
  share_values?: boolean;
}

export interface Edits {
  fields: Record<string, FieldEdit>;
  // Each table's name column, or null for none; a table left out keeps the drafted one.
  labels?: Record<string, string | null>;
}

export interface FieldTable {
  name: string;
  fields: Field[];
  label: string | null;
  label_options: string[];
}

export interface ClarificationOption {
  description: string;
  intent: unknown;
  validation: { ok: boolean; attempts: { issues: { code: string; message: string }[] }[] };
  sql: string;
  params: Record<string, unknown> | null;
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
  tied_at_cutoff?: boolean;
  tied_within_group?: boolean;
}

export interface Clarification {
  prompt: string;
  options: ClarificationOption[];
}

export interface Answer {
  trace_id?: string;
  question: string;
  intent: unknown;
  validation: { ok: boolean; attempts: { issues: { code: string; message: string }[] }[] };
  sql: string | null;
  params: Record<string, unknown> | null;
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
  tied_at_cutoff?: boolean;
  tied_within_group?: boolean;
  refusal: string | null;
  explanation: { message: string; suggestion: string } | null;
  clarification?: Clarification | null;
  // The tables and fields the server kept from the AI for this ask, when any were.
  hidden?: string[];
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

let workspaceId: string | null = null;

export function useWorkspace(id: string | null): void {
  workspaceId = id;
}

async function call<T>(
  method: string,
  path: string,
  body?: BodyInit,
  json = true,
  fileName?: string,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (workspaceId) headers["X-Workspace-Id"] = workspaceId;
  // A header, not the URL, so the name stays out of access logs.
  if (fileName !== undefined) headers["X-File-Name"] = encodeURIComponent(fileName);
  if (body !== undefined && json) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { method, headers, body });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const message =
      typeof detail === "string" ? detail : "Something went wrong. Try again in a minute.";
    throw new ApiError(message, response.status);
  }
  return data as T;
}

export const api = {
  timeZones: () => call<string[]>("GET", "/api/time-zones"),
  create: (time_zone: string) =>
    call<Status>("POST", "/api/workspaces", JSON.stringify({ time_zone })),
  status: () => call<Status>("GET", "/api/workspace"),
  upload: (file: File) => call<Status>("PUT", "/api/workspace/files", file, false, file.name),
  remove: (name: string) =>
    call<Status>("DELETE", "/api/workspace/files", undefined, true, name),
  check: () => call<Status>("POST", "/api/workspace/check"),
  fields: () => call<{ tables: FieldTable[]; edits: Edits }>(
    "GET",
    "/api/workspace/fields",
  ),
  preview: (edits: Edits) =>
    call<{ prompt: string; truncation: string[] }>(
      "POST",
      "/api/workspace/preview",
      JSON.stringify(edits),
    ),
  confirm: (edits: Edits) => call<Status>("POST", "/api/workspace/confirm", JSON.stringify(edits)),
  starters: () => call<{ questions: string[] }>("GET", "/api/workspace/starters"),
  ask: (question: string) =>
    call<Answer>("POST", "/api/workspace/ask", JSON.stringify({ question })),
  pick: (trace_id: string, choice: number) =>
    call<{ ok: boolean; trace_id: string; choice: number }>(
      "POST",
      "/api/workspace/ask/pick",
      JSON.stringify({ trace_id, choice }),
    ),
  remove_workspace: () => call<{ deleted: boolean }>("DELETE", "/api/workspace"),
};

// The demo database the front page asks. Its example questions are the recorded ones,
// so they answer even where live answers are switched off.
export const DEMO_SCHEMA = "fieldservice";

export const demo = {
  examples: () => call<string[]>("GET", `/schemas/${DEMO_SCHEMA}/examples`),
  // `hidden` goes only when something is switched off, so a plain ask is sent as before.
  ask: (question: string, hidden: string[] = []) =>
    call<Answer>(
      "POST",
      "/ask",
      JSON.stringify(hidden.length ? { schema_id: DEMO_SCHEMA, question, hidden } : { schema_id: DEMO_SCHEMA, question }),
    ),
};
