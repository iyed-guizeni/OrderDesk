// A thin client for the visitor API. The sandbox cookie is HttpOnly: the page never sees it, the browser sends it.

import type {
  AuditEvent,
  Customer,
  EmailSummary,
  LineChange,
  PersonaKey,
  Personas,
  PublicConfig,
  Quotation,
  RejectReason,
  Review,
  ReviewResult,
  Sample,
  Sandbox,
  StoredReply,
} from "./types";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly errors: string[] = [],
  ) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const errors: string[] = Array.isArray(data.errors) ? data.errors : [];
    throw new ApiError(response.status, describe(data.detail) ?? errors[0] ?? `HTTP ${response.status}`, errors);
  }
  return data as T;
}

/** FastAPI sends a string, or a list of validation problems. */
function describe(detail: unknown): string | undefined {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => item?.msg ?? String(item)).join("; ");
  return undefined;
}

export const api = {
  config: () => call<PublicConfig>("GET", "/config"),
  sandbox: () => call<Sandbox>("GET", "/sandbox"),
  createSandbox: (captcha?: string) => call<Sandbox>("POST", "/sandboxes", captcha ? { captcha } : {}),
  deleteSandbox: () => call<void>("DELETE", "/sandbox"),

  samples: () => call<Sample[]>("GET", "/samples"),
  personas: () => call<Personas>("GET", "/personas"),
  customers: () => call<Customer[]>("GET", "/customers"),
  sendSample: (sample: string) => call<{ email_id: number; status: string }>("POST", "/mailbox/send", { sample }),
  sendText: (sender: string, subject: string, body: string) =>
    call<{ email_id: number; status: string }>("POST", "/mailbox/send", { sender, subject, body }),
  emails: () => call<EmailSummary[]>("GET", "/emails"),

  review: (emailId: number) => call<Review>("GET", `/reviews/${emailId}`),
  audit: (emailId: number) => call<AuditEvent[]>("GET", `/reviews/${emailId}/audit`),
  approve: (emailId: number, persona: PersonaKey, changes: LineChange[]) =>
    call<ReviewResult>("POST", `/reviews/${emailId}/approve`, { persona, changes }),
  submit: (emailId: number, persona: PersonaKey, changes: LineChange[]) =>
    call<ReviewResult>("POST", `/reviews/${emailId}/submit`, { persona, changes }),
  reject: (emailId: number, persona: PersonaKey, reason: RejectReason, notifyClient: boolean) =>
    call<ReviewResult>("POST", `/reviews/${emailId}/reject`, { persona, reason, notify_client: notifyClient }),

  reply: (emailId: number) => call<StoredReply>("GET", `/replies/${emailId}`),
  sendReply: (emailId: number, persona: PersonaKey, text: string) =>
    call<{ outcome: string }>("POST", `/replies/${emailId}/send`, { persona, text }),
  discardReply: (emailId: number, persona: PersonaKey) =>
    call<{ outcome: string }>("POST", `/replies/${emailId}/discard`, { persona }),

  quotations: () => call<Quotation[]>("GET", "/erp/quotations"),
};
