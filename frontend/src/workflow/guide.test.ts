import { expect, test } from "vitest";

import type { EmailSummary, Persona } from "../api/types";
import { guide } from "./guide";

const LEA: Persona = { key: "lea", name: "Léa", role: "sales_assistant", approval_limit: 1000 };
const MARC: Persona = { key: "marc", name: "Marc", role: "sales_manager", approval_limit: null };

function email(overrides: Partial<EmailSummary> = {}): EmailSummary {
  return {
    email_id: 1,
    from_name: "Julien Martin",
    from_address: "achats@plomberie-durand.example",
    subject: "Commande",
    received_at: "2026-12-10T10:00:00Z",
    job_status: "done",
    workflow_status: "finished",
    erp_quotation_id: null,
    reply_status: null,
    ...overrides,
  };
}

test("with no email yet, the visitor is told to send one", () => {
  expect(guide([], LEA)).toEqual({ step: 1, hint: expect.stringContaining("send it as the client") });
});

test("while an email is processed, the visitor watches", () => {
  expect(guide([email({ job_status: "running", workflow_status: "running" })], LEA).step).toBe(2);
  expect(guide([email({ job_status: "pending", workflow_status: null })], LEA).step).toBe(2);
});

test("an assistant at the review gate learns her limit and the way around it", () => {
  const { step, hint } = guide([email({ workflow_status: "waiting_review" })], LEA);
  expect(step).toBe(3);
  expect(hint).toContain("Léa approves up to €1,000.00");
  expect(hint).toContain("submit it");
});

test("a manager at the review gate is simply asked to decide", () => {
  expect(guide([email({ workflow_status: "waiting_review" })], MARC).hint).not.toContain("submit");
});

test("a waiting decision beats a newer email still running", () => {
  const emails = [email({ email_id: 2, job_status: "running" }), email({ email_id: 1, reply_status: "waiting" })];
  expect(guide(emails, MARC)).toEqual({ step: 3, hint: expect.stringContaining("reply to the client is drafted") });
});

test("after the reply is sent, the visitor is pointed to the inbox and the ERP", () => {
  const { step, hint } = guide([email({ reply_status: "sent", workflow_status: "approved" })], MARC);
  expect(step).toBe(4);
  expect(hint).toContain("client inbox");
});

test("a failed email says so", () => {
  expect(guide([email({ job_status: "failed", workflow_status: null })], MARC).hint).toContain("could not be processed");
});
