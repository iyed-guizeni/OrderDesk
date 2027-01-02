// The API's JSON, mirrored from the Python models (api/app.py, domain/*.py). Keep in sync when those change.

export type Sandbox = { id: number; pack: string; mailbox: string; expires_at: string };

export type Language = "fr" | "en";
export type Sample = { key: string; language: Language; sender_name: string; sender: string; subject: string; body: string };
export type Customer = { email: string; name: string };
export type PublicConfig = {
  turnstile_site_key: string | null;
  max_subject_chars: number;
  max_email_chars: number;
  // product page: set by the server's configuration; null hides that link or line
  contact_linkedin_url: string | null;
  source_code_url: string | null;
  publisher_name: string | null;
  hosting_provider: string | null;
};

export type Role = "sales_assistant" | "sales_manager";
export type PersonaKey = "lea" | "marc";
export type Persona = { key: PersonaKey; name: string; role: Role; approval_limit: number | null };
export type Personas = { personas: Persona[]; four_eyes_above: number };

export type EmailSummary = {
  email_id: number;
  from_name: string | null;
  from_address: string;
  subject: string | null;
  received_at: string;
  job_status: "pending" | "running" | "done" | "failed" | null;
  workflow_status: "running" | "waiting_review" | "reviewing" | "approved" | "rejected" | "finished" | null;
  erp_quotation_id: string | null;
  reply_status: "waiting" | "deciding" | "sent" | "discarded" | null;
};

export type Product = {
  code: string;
  name: string;
  family: string;
  finish: string | null;
  uom: string;
  active: boolean;
  list_price: number | null;
};

export type LineIssue = "no_product" | "no_quantity" | "no_price" | "discontinued" | "unit_differs";

export type DraftLine = {
  line_index: number;
  raw_text: string;
  quantity: number | null;
  unit: string | null;
  product: Product | null;
  unit_price: number | null;
  line_total: number | null;
  issues: LineIssue[];
  evidence: string | null;
  change?: "kept" | "changed" | "added" | null; // an amendment: what happened to this line
};

export type DraftOrder = {
  customer_id: number | null;
  po_number: string | null;
  lines: DraftLine[];
  order_issues: { kind: string; detail: string; order_id?: string | null }[];
  total: number;
};

export type ClientOrder = {
  order_id: string;
  state: "draft" | "confirmed" | "cancelled";
  date: string;
  client_ref: string | null;
  lines: { code: string; name: string; finish: string | null; quantity: number }[];
};

/** An amendment or a cancellation of an existing draft quotation (null for a new order). */
export type OrderChange = { kind: "amend" | "cancel"; order: ClientOrder; found_by: "reference" | "agent"; evidence: string };

export type Review = {
  email_id: number;
  draft: DraftOrder;
  errors: string[];
  submitted_by: string | null;
  change?: OrderChange | null;
};

export type LineChange = { line_index: number; code?: string; quantity?: number; remove?: boolean };

export type ReviewResult = {
  outcome: "approved" | "rejected" | "submitted" | "asked_again" | "not_waiting";
  errors: string[];
  erp_quotation_id: string | null;
  reply_waiting: boolean;
  submitted_by: string | null;
};

export type RejectReason = "duplicate" | "not_an_order" | "cannot_fulfil" | "other";

export type Handoff = {
  label: string;
  team: "sales" | "after_sales" | "accounting" | "logistics" | "none";
  priority: "normal" | "urgent";
  summary: string | null;
  written_by: "llm" | "code";
  order_id?: string | null;
  order_state?: "draft" | "confirmed" | "cancelled" | null;
  order_note?: string | null;
};

export type StoredReply = {
  email_id: number;
  kind: "confirmation" | "rejection" | "quote" | "acknowledgement" | "amended" | "cancelled" | "change_refused";
  language: "fr" | "en";
  subject: string;
  draft_body: string;
  drafted_by: "llm" | "template";
  status: "waiting" | "deciding" | "sent" | "discarded";
  final_body: string | null;
  decided_by: string | null;
  created_at: string;
  decided_at: string | null;
  handoff: Handoff | null;
};

export type Quotation = {
  id: string;
  state: string;
  customer: string | null;
  client_ref: string | null;
  lines: { code: string; name: string | null; finish: string | null; quantity: number; unit_price: number | null }[];
  total: number;
};

export type AuditEvent = {
  actor: string;
  role: Role | null;
  action: "submitted" | "approved" | "rejected" | "refused" | "reply_sent" | "reply_discarded";
  details: Record<string, unknown>;
  created_at: string;
};

export type WorkflowEventType =
  | "node_started"
  | "node_finished"
  | "node_failed"
  | "waiting"
  | "tool_call"
  | "llm_call"
  | "finished"
  | "failed";

export type WorkflowEvent = {
  seq: number;
  email_id: number;
  type: WorkflowEventType;
  node: string | null;
  facts: Record<string, unknown>;
  ms: number | null;
  at: string; // ISO time the event was recorded
};
