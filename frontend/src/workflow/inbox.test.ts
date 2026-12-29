import { expect, test } from "vitest";

import type { EmailSummary } from "../api/types";
import { inboxStatus, sentStatus } from "./inbox";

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

test("an email at a human gate is to do", () => {
  expect(inboxStatus(email({ workflow_status: "waiting_review" }))).toMatchObject({ text: "Needs approval", group: "todo" });
  expect(inboxStatus(email({ reply_status: "waiting" }))).toMatchObject({ text: "Reply to send", group: "todo" });
});

test("an email the worker holds is in progress, not ticked", () => {
  expect(inboxStatus(email({ job_status: "pending", workflow_status: null }))).toMatchObject({ group: "progress", tick: false });
  expect(inboxStatus(email({ job_status: "running", workflow_status: "running" }))).toMatchObject({ text: "Processing" });
  // approved: the reply is being drafted
  expect(inboxStatus(email({ workflow_status: "approved" })).group).toBe("progress");
});

test("a replied, rejected or handed-off email is done and ticked", () => {
  expect(inboxStatus(email({ workflow_status: "approved", reply_status: "sent" }))).toMatchObject({ text: "Processed", tick: true });
  expect(inboxStatus(email({ workflow_status: "rejected" }))).toMatchObject({ group: "done", tick: true });
  expect(inboxStatus(email())).toMatchObject({ text: "Handled", tick: true });
});

test("a failed email is red and never ticked, even with a status left behind", () => {
  expect(inboxStatus(email({ job_status: "failed", workflow_status: "waiting_review" }))).toMatchObject({ tone: "bad", tick: false });
});

test("the client only learns whether the company answered", () => {
  expect(sentStatus(email({ job_status: "running", workflow_status: "running" })).text).toBe("Waiting for the company");
  expect(sentStatus(email({ workflow_status: "waiting_review" })).text).toBe("Waiting for the company");
  expect(sentStatus(email({ reply_status: "sent" })).text).toBe("Reply received");
  expect(sentStatus(email({ workflow_status: "finished", reply_status: "waiting" })).text).toBe("Waiting for the company");
});
