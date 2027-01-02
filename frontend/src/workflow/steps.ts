// Turns the raw workflow events (GET /api/events) into what the page shows: step names, kinds and log lines.
// Pure functions, unit-tested in steps.test.ts.

import type { WorkflowEvent } from "../api/types";
import { boxOf } from "./layout";

export type StepKind = "code" | "llm" | "agent" | "human" | "erp";

export type StepInfo = { label: string; kind: StepKind };

export const STEPS: Record<string, StepInfo> = {
  classification: { label: "Classify", kind: "llm" },
  new_order: { label: "Extract lines", kind: "llm" },
  quote_request: { label: "Quote: extract", kind: "llm" },
  handoff: { label: "Hand-off note", kind: "llm" },
  link: { label: "Find the order", kind: "code" },
  link_agent: { label: "Linker agent", kind: "agent" },
  read_changes: { label: "Read the change", kind: "llm" },
  resolve: { label: "Resolve lines", kind: "code" },
  choose: { label: "Pick a candidate", kind: "llm" },
  resolve_agent: { label: "Resolver agent", kind: "agent" },
  validate: { label: "Validate", kind: "code" },
  review: { label: "Your approval", kind: "human" },
  write_draft: { label: "Write to ERP", kind: "erp" },
  learn: { label: "Learn wording", kind: "code" },
  draft_reply: { label: "Draft reply", kind: "llm" },
  reply_gate: { label: "Send the reply?", kind: "human" },
};

export const KIND_TEXT: Record<StepKind, { name: string; desc: string }> = {
  code: { name: "code", desc: "Plain code. Same input, same output, no AI." },
  llm: { name: "LLM", desc: "One model call with a fixed output shape." },
  agent: { name: "agent", desc: "Read-only tools, at most 8 calls, must cite evidence." },
  human: { name: "you", desc: "The workflow pauses until a person decides." },
  erp: { name: "ERP", desc: "The only write, and only after approval." },
};

export function stepInfo(node: string | null): StepInfo {
  if (node === null) return { label: "Workflow", kind: "code" };
  return STEPS[boxOf(node)] ?? { label: node.replace(/_/g, " "), kind: "code" };
}

export function money(amount: unknown): string {
  if (typeof amount !== "number" || !Number.isFinite(amount)) return "–";
  return amount.toLocaleString("en-GB", { style: "currency", currency: "EUR" });
}

const TEAMS: Record<string, string> = {
  sales: "the sales team",
  after_sales: "the after-sales team",
  accounting: "accounting",
  logistics: "logistics",
  none: "nobody (no action needed)",
};

const REPLY_KINDS: Record<string, string> = {
  confirmation: "Confirmation",
  rejection: "Refusal",
  quote: "Priced reply",
  acknowledgement: "Acknowledgement",
  amended: "Change confirmation",
  cancelled: "Cancellation confirmation",
  change_refused: "Refused-change reply",
};

const ORDER_STATES: Record<string, string> = { draft: "draft quotation", confirmed: "confirmed order", cancelled: "cancelled" };

function orderText(order: unknown, state: unknown): string {
  return `${String(order)} (${ORDER_STATES[String(state)] ?? String(state)})`;
}

const LABELS: Record<string, string> = {
  new_order: "new order",
  amendment: "amendment",
  cancellation: "cancellation",
  quote_request: "quote request",
  after_sales: "after-sales",
  other: "other",
};

function plural(count: unknown, word: string): string {
  const n = typeof count === "number" ? count : 0;
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function finishedText(node: string | null, f: Record<string, unknown>): string {
  switch (node) {
    case "classification": {
      const label = LABELS[String(f.label)] ?? String(f.label);
      const also = Array.isArray(f.also_contains) && f.also_contains.length ? ` (also: ${f.also_contains.join(", ")})` : "";
      return `Classified as ${label}, ${f.confidence} confidence${also}`;
    }
    case "new_order":
      return `${plural(f.lines, "line")} extracted, PO ${f.po ?? "none"}`;
    case "quote_request":
      return `${plural(f.lines, "product")} to price`;
    case "handoff": {
      const urgent = f.priority === "urgent" ? ", urgent" : "";
      const by = f.written_by === "code" ? " (note written by code: the model was unavailable)" : "";
      const about = f.order ? `, about ${orderText(f.order, f.order_state)}` : "";
      return `Handed to ${TEAMS[String(f.team)] ?? String(f.team)}${urgent}${about}${by}`;
    }
    case "link":
      if (f.found) return `Order ${orderText(f.order, f.state)} found from a reference in the email`;
      if (f.ask_agent) return "No single order reference: the Linker agent looks";
      return "No order to change: a colleague takes over";
    case "link_agent":
      if (f.found) return `Linker agent found ${orderText(f.order, f.state)}, checked by code`;
      return "Linker agent found no order it could prove: a colleague takes over";
    case "read_changes":
      if (f.change === "cancel") return `Cancellation proposed (total ${money(f.total)})`;
      if (f.change === "amend") return `Change read: ${plural(f.lines, "line")} to match to products`;
      return "No clear change to make: a colleague takes over";
    case "resolve":
    case "choose":
    case "resolve_agent": {
      const left = typeof f.lines === "number" && typeof f.resolved === "number" ? f.lines - f.resolved : 0;
      const open = left > 0 ? `, ${left} still open` : "";
      return `${plural(f.resolved, "line")} matched to a product${open}`;
    }
    case "validate": {
      const duplicate = f.duplicate_of ? `, may repeat ${f.duplicate_of}` : "";
      return `Checked: total ${money(f.total)}, ${plural(f.issues, "issue")}${duplicate}`;
    }
    case "review": {
      const who = f.by ? ` by ${f.by}` : "";
      if (f.decision === "approve") return `Approved${who}, total ${money(f.total)}`;
      return `Rejected${who}`;
    }
    case "write_draft":
      if (f.duplicate_of) return `Not written: ${f.duplicate_of} was written while this order waited. Back to review`;
      if (f.action === "amended") return `Draft quotation ${f.quotation} changed in the ERP`;
      if (f.action === "cancelled") return `Draft quotation ${f.quotation} cancelled in the ERP`;
      return `Draft quotation ${f.quotation} written to the ERP`;
    case "learn":
      return `${plural(f.learned, "client wording")} remembered for next time`;
    case "draft_reply":
      return `${REPLY_KINDS[String(f.kind)] ?? "Reply"} drafted in ${String(f.language).toUpperCase()} (${f.drafted_by === "llm" ? "by the model" : "from a template"})`;
    case "reply_gate":
      return f.decision === "send" ? "Reply sent to the client" : "Reply discarded";
    default:
      return `${stepInfo(node).label} done`;
  }
}

function waitingText(f: Record<string, unknown>): string {
  if (f.gate === "reply") return "Paused: the reply waits for you to send it";
  if (f.submitted_by) return `Paused: changes submitted by ${f.submitted_by}, waiting for someone else's approval`;
  if (typeof f.refused === "number") return `Paused: the decision was refused (${plural(f.refused, "reason")}), still waiting`;
  return "Paused: the order waits for your approval";
}

function toolText(f: Record<string, unknown>): string {
  const args = Object.entries((f.args as Record<string, string>) ?? {})
    .map(([key, value]) => `${key}=${value}`)
    .join(", ");
  return `${f.tool}(${args}) → ${f.result}`;
}

/** One model call: provider, model, time, tokens, and how it was served. */
export function llmCallText(f: Record<string, unknown>): string {
  const attempts = Number(f.attempts ?? 1);
  if (f.ok === false) return `No model answered (${attempts} attempt${attempts === 1 ? "" : "s"})`;
  const parts = [String(f.provider), String(f.model)];
  if (typeof f.ms === "number") parts.push(`${(f.ms / 1000).toFixed(1)} s`);
  if (typeof f.tokens_in === "number" && typeof f.tokens_out === "number") {
    parts.push(`${(f.tokens_in + f.tokens_out).toLocaleString("en-US")} tokens`);
  }
  if (f.fallback === true) parts.push("fallback");
  else if (attempts > 1) parts.push(`${attempts} attempts`);
  return parts.join(" · ");
}

/** One log line per event. */
export function describe(event: WorkflowEvent): string {
  const f = event.facts ?? {};
  switch (event.type) {
    case "node_started":
      return `${stepInfo(event.node).label} started`;
    case "node_finished":
      return finishedText(event.node, f);
    case "node_failed":
      return `${stepInfo(event.node).label} failed`;
    case "waiting":
      return waitingText(f);
    case "tool_call":
      return toolText(f);
    case "llm_call":
      return `Model call: ${llmCallText(f)}`;
    case "finished":
      return "Workflow finished";
    case "failed":
      return f.will_retry ? "The run failed: it will be retried automatically" : "The run failed: a person must look at it";
  }
}

export type StepState = "active" | "done" | "waiting" | "failed";

/** The state of each step for one email, after replaying its events in order. */
export function stepStates(events: WorkflowEvent[]): Record<string, StepState> {
  const states: Record<string, StepState> = {};
  for (const event of events) {
    if (event.node === null) continue;
    if (event.type === "node_started") states[event.node] = "active";
    else if (event.type === "node_finished") states[event.node] = "done";
    else if (event.type === "node_failed") states[event.node] = "failed";
    else if (event.type === "waiting") states[event.node] = "waiting";
  }
  return states;
}

export type RunStatus = { text: string; tone: "idle" | "run" | "wait" | "end" | "bad" };

/** The one-line status above the graph, from the last event of the email. */
export function runStatus(events: WorkflowEvent[]): RunStatus {
  const last = events[events.length - 1];
  if (last === undefined) return { text: "Idle. Send an email to start.", tone: "idle" };
  if (last.type === "waiting") return { text: waitingText(last.facts), tone: "wait" };
  if (last.type === "finished") return { text: "Finished.", tone: "end" };
  if (last.type === "failed" || last.type === "node_failed") return { text: describe(last), tone: "bad" };
  const running = [...events].reverse().find((event) => event.type === "node_started");
  const info = stepInfo(running?.node ?? null);
  return { text: `Running: ${info.label} (${KIND_TEXT[info.kind].name})`, tone: "run" };
}

// ---------- the graph view: where the envelope is, the path it took, what its card says ----------


/** The boxes the email entered, in order (each step once per visit; a gate re-entered after a refusal is one visit). */
export function visitedBoxes(events: WorkflowEvent[]): string[] {
  const visited: string[] = [];
  for (const event of events) {
    if (event.type !== "node_started" || event.node === null) continue;
    const current = boxOf(event.node);
    if (visited[visited.length - 1] !== current) visited.push(current);
  }
  return visited;
}

/** The edges the email travelled, as "from>to" keys. */
export function travelledEdges(events: WorkflowEvent[]): Set<string> {
  const visited = visitedBoxes(events);
  const edges = new Set<string>();
  for (let i = 1; i < visited.length; i += 1) edges.add(`${visited[i - 1]}>${visited[i]}`);
  return edges;
}

export type EnvelopeLook = "closed" | "open" | "sealed" | "sent";

/** Closed on arrival, opened while it is read, sealed once approved, open again for the reply, ticked once sent. */
export function envelopeLook(events: WorkflowEvent[]): EnvelopeLook {
  const visited = visitedBoxes(events);
  const at = visited[visited.length - 1];
  const sent = events.some((e) => e.type === "node_finished" && e.node === "reply_gate" && e.facts.decision === "send");
  if (sent) return "sent";
  if (at === undefined || at === "classification") return "closed";
  if (["review", "write_draft", "learn"].includes(at)) return "sealed";
  return "open";
}

/** Up to four short facts for the envelope's card, from a finished step's whitelisted facts. */
export function cardFacts(event: WorkflowEvent | undefined): [string, string][] {
  if (event === undefined) return [];
  const rows: [string, string][] = [];
  for (const [key, value] of Object.entries(event.facts ?? {})) {
    if (value === null || value === undefined || key === "items") continue;
    if (Array.isArray(value)) {
      if (value.length) rows.push([key.replace(/_/g, " "), value.join(", ")]);
      continue;
    }
    const text = key === "total" ? money(value) : typeof value === "object" ? JSON.stringify(value) : String(value);
    rows.push([key.replace(/_/g, " "), text]);
  }
  return rows.slice(0, 4);
}
