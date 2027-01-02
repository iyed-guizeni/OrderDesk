import { describe as group, expect, test } from "vitest";

import type { WorkflowEvent } from "../api/types";
import {
  cardFacts,
  describe,
  envelopeLook,
  llmCallText,
  money,
  runStatus,
  stepInfo,
  stepStates,
  travelledEdges,
  visitedBoxes,
} from "./steps";

let seq = 0;
function event(type: WorkflowEvent["type"], node: string | null, facts: Record<string, unknown> = {}): WorkflowEvent {
  seq += 1;
  return { seq, email_id: 1, type, node, facts, ms: 10, at: "2026-12-07T10:00:00Z" };
}

group("describe", () => {
  test("a classification says the label and the confidence", () => {
    const text = describe(event("node_finished", "classification", { label: "new_order", confidence: "high", also_contains: [] }));
    expect(text).toBe("Classified as new order, high confidence");
  });

  test("resolution counts the lines still open", () => {
    expect(describe(event("node_finished", "resolve", { resolved: 2, lines: 3 }))).toBe(
      "2 lines matched to a product, 1 still open",
    );
    expect(describe(event("node_finished", "resolve_agent", { resolved: 1, lines: 1 }))).toBe("1 line matched to a product");
  });

  test("a review names who decided", () => {
    const facts = { decision: "approve", by: "Marc", role: "sales_manager", total: 1113 };
    expect(describe(event("node_finished", "review", facts))).toBe("Approved by Marc, total €1,113.00");
  });

  test("a submitted draft says who submitted it", () => {
    expect(describe(event("waiting", "review", { gate: "review", submitted_by: "Léa" }))).toContain("submitted by Léa");
  });

  test("an agent tool call shows the call and the short result", () => {
    const facts = { tool: "find_past_orders", args: { limit: "3" }, result: "SO-2291: CAR-35 x4", call: 1, max_calls: 8 };
    expect(describe(event("tool_call", "resolve_agent", facts))).toBe("find_past_orders(limit=3) → SO-2291: CAR-35 x4");
  });

  test("finding the order names it and its state, or says who looks next", () => {
    expect(describe(event("node_finished", "link", { found: true, order: "DRAFT-0003", state: "draft", by: "reference" }))).toBe(
      "Order DRAFT-0003 (draft quotation) found from a reference in the email",
    );
    expect(describe(event("node_finished", "link", { found: false, ask_agent: true }))).toContain("Linker agent looks");
    expect(describe(event("node_finished", "link_agent", { found: true, order: "SO-1042", state: "confirmed" }))).toBe(
      "Linker agent found SO-1042 (confirmed order), checked by code",
    );
  });

  test("a proposed change, a cancellation and the ERP write say what they do", () => {
    expect(describe(event("node_finished", "read_changes", { change: "amend", lines: 2 }))).toBe(
      "Change read: 2 lines to match to products",
    );
    expect(describe(event("node_finished", "read_changes", { change: "cancel", total: 10 }))).toContain("Cancellation");
    expect(describe(event("node_finished", "write_draft", { quotation: "DRAFT-0003", action: "cancelled" }))).toBe(
      "Draft quotation DRAFT-0003 cancelled in the ERP",
    );
  });

  test("a possible duplicate is named at Validate, and a write that found one says it went back", () => {
    expect(describe(event("node_finished", "validate", { total: 1335, issues: 1, duplicate_of: "DRAFT-0001" }))).toMatch(
      /^Checked: total .+, 1 issue, may repeat DRAFT-0001$/,
    );
    expect(describe(event("node_finished", "write_draft", { quotation: null, duplicate_of: "DRAFT-0001" }))).toBe(
      "Not written: DRAFT-0001 was written while this order waited. Back to review",
    );
  });

  test("a hand-off about a confirmed order names it", () => {
    const facts = { team: "sales", priority: "normal", written_by: "llm", order: "SO-1042", order_state: "confirmed" };
    expect(describe(event("node_finished", "handoff", facts))).toBe(
      "Handed to the sales team, about SO-1042 (confirmed order)",
    );
  });

  test("a failure says whether it will be retried", () => {
    expect(describe(event("failed", null, { will_retry: true }))).toContain("retried");
    expect(describe(event("failed", null, { will_retry: false }))).toContain("a person");
  });
});

group("step states and status", () => {
  test("each step ends in its last state", () => {
    const events = [
      event("node_started", "classification"),
      event("node_finished", "classification"),
      event("node_started", "review"),
      event("waiting", "review", { gate: "review" }),
    ];

    expect(stepStates(events)).toEqual({ classification: "done", review: "waiting" });
    expect(runStatus(events)).toEqual({ text: "Paused: the order waits for your approval", tone: "wait" });
  });

  test("a running step is named in the status", () => {
    expect(runStatus([event("node_started", "new_order")])).toEqual({ text: "Running: Extract lines (LLM)", tone: "run" });
  });

  test("no events means idle", () => {
    expect(runStatus([]).tone).toBe("idle");
  });

  test("the old stub branches are shown as the hand-off", () => {
    expect(stepInfo("after_sales")).toEqual({ label: "Hand-off note", kind: "llm" });
  });

  test("a hand-off names the team, and says when code wrote the note", () => {
    expect(describe(event("node_finished", "handoff", { team: "after_sales", priority: "urgent", written_by: "llm" }))).toBe(
      "Handed to the after-sales team, urgent",
    );
    expect(describe(event("node_finished", "handoff", { team: "sales", priority: "normal", written_by: "code" }))).toBe(
      "Handed to the sales team (note written by code: the model was unavailable)",
    );
  });

  test("the drafted reply says its kind", () => {
    expect(describe(event("node_finished", "draft_reply", { kind: "quote", language: "fr", drafted_by: "llm" }))).toBe(
      "Priced reply drafted in FR (by the model)",
    );
  });

  test("money is in euros, and a missing amount is a dash", () => {
    expect(money(646)).toBe("€646.00");
    expect(money(null)).toBe("–");
  });
});

group("the graph view", () => {
  const run = [
    event("node_started", "classification"),
    event("node_finished", "classification"),
    event("node_started", "new_order"),
    event("node_started", "resolve"),
    event("node_started", "resolve_agent"),
    event("tool_call", "resolve_agent", { tool: "find_past_orders" }),
    event("node_started", "validate"),
    event("node_started", "review"),
    event("waiting", "review", { gate: "review" }),
    event("node_started", "review"), // resumed after a refusal: still one visit
    event("waiting", "review", { gate: "review", refused: 1 }),
  ];

  test("each box visited is listed once per visit", () => {
    expect(visitedBoxes(run)).toEqual(["classification", "new_order", "resolve", "resolve_agent", "validate", "review"]);
  });

  test("the travelled edges follow the real path, not every possible edge", () => {
    const edges = travelledEdges(run);
    expect(edges.has("resolve>resolve_agent")).toBe(true);
    expect(edges.has("resolve>validate")).toBe(false);
  });

  test("events of the old stub branches land in the hand-off box", () => {
    expect(visitedBoxes([event("node_started", "classification"), event("node_started", "after_sales")])).toEqual([
      "classification",
      "handoff",
    ]);
  });

  test("a quote goes from Validate straight to the reply", () => {
    const quote = ["classification", "quote_request", "resolve", "validate", "draft_reply", "reply_gate"].map((node) =>
      event("node_started", node),
    );
    const edges = travelledEdges(quote);
    expect(edges.has("validate>draft_reply")).toBe(true);
    expect(edges.has("validate>review")).toBe(false);
  });

  test("the envelope is sealed at the review and ticked once the reply is sent", () => {
    expect(envelopeLook(run)).toBe("sealed");
    expect(envelopeLook([...run, event("node_finished", "reply_gate", { decision: "send" })])).toBe("sent");
    expect(envelopeLook([])).toBe("closed");
  });

  test("card facts are short, readable and skip the per-line list", () => {
    const facts = cardFacts(event("node_finished", "validate", { lines: 2, total: 1335, issues: 0, items: [{}] }));
    expect(facts).toEqual([
      ["lines", "2"],
      ["total", "€1,335.00"],
      ["issues", "0"],
    ]);
  });
});

group("model calls", () => {
  const served = { task: "classify", provider: "nvidia", model: "nemotron-3.5", ok: true, attempts: 1, fallback: false, ms: 1420, tokens_in: 812, tokens_out: 64 };

  test("a call shows provider, model, time and tokens", () => {
    expect(llmCallText(served)).toBe("nvidia · nemotron-3.5 · 1.4 s · 876 tokens");
    expect(describe(event("llm_call", "classification", served))).toBe("Model call: nvidia · nemotron-3.5 · 1.4 s · 876 tokens");
  });

  test("a fallback and a retry are named", () => {
    expect(llmCallText({ ...served, provider: "gemini", fallback: true, attempts: 3 })).toBe("gemini · nemotron-3.5 · 1.4 s · 876 tokens · fallback");
    expect(llmCallText({ ...served, attempts: 2 })).toBe("nvidia · nemotron-3.5 · 1.4 s · 876 tokens · 2 attempts");
  });

  test("unknown tokens are left out and a failed call says so", () => {
    expect(llmCallText({ ...served, tokens_in: null, tokens_out: null })).toBe("nvidia · nemotron-3.5 · 1.4 s");
    expect(llmCallText({ ...served, ok: false, provider: null, model: null, attempts: 8 })).toBe("No model answered (8 attempts)");
  });

  test("a model call does not move the envelope or change a step's state", () => {
    const events = [event("node_started", "classification"), event("llm_call", "classification", served)];
    expect(visitedBoxes(events)).toEqual(["classification"]);
    expect(stepStates(events)).toEqual({ classification: "active" });
  });
});
