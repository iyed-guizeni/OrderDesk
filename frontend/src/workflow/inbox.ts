// The company inbox: where each email stands, in the company's words. Pure, unit-tested.
import type { EmailSummary } from "../api/types";

/** todo: a person must act; progress: OrderDesk is on it; done: nothing left to do (failed included). */
export type InboxGroup = "todo" | "progress" | "done";
export type InboxTone = "todo" | "run" | "ok" | "muted" | "bad";
export type InboxStatus = { text: string; tone: InboxTone; group: InboxGroup; tick: boolean };

export function inboxStatus(email: EmailSummary): InboxStatus {
  if (email.job_status === "failed") return { text: "Failed", tone: "bad", group: "done", tick: false };
  if (email.workflow_status === "waiting_review") return { text: "Needs approval", tone: "todo", group: "todo", tick: false };
  if (email.reply_status === "waiting") return { text: "Reply to send", tone: "todo", group: "todo", tick: false };
  if (email.workflow_status === "reviewing" || email.reply_status === "deciding") {
    return { text: "Saving decision", tone: "run", group: "progress", tick: false };
  }
  if (email.reply_status === "sent") return { text: "Processed", tone: "ok", group: "done", tick: true };
  if (email.reply_status === "discarded") return { text: "Reply discarded", tone: "muted", group: "done", tick: true };
  if (email.workflow_status === "rejected") return { text: "Rejected", tone: "muted", group: "done", tick: true };
  if (email.job_status === "pending") return { text: "Queued", tone: "run", group: "progress", tick: false };
  if (email.job_status === "running" || email.workflow_status === "running" || email.workflow_status === "approved") {
    return { text: "Processing", tone: "run", group: "progress", tick: false };
  }
  return { text: "Handled", tone: "muted", group: "done", tick: true };
}

/** What the client sees of an email they sent. */
export function sentStatus(email: EmailSummary): { text: string; tone: InboxTone } {
  if (email.job_status === "failed") return { text: "Not processed", tone: "bad" };
  if (email.reply_status === "sent") return { text: "Reply received", tone: "ok" };
  if (email.reply_status === "waiting" || email.reply_status === "deciding") return { text: "Waiting for the company", tone: "run" };
  const closed = email.reply_status === "discarded" || email.workflow_status === "rejected" || email.workflow_status === "finished";
  if (closed) return { text: "Handled by the company", tone: "muted" };
  return { text: "Waiting for the company", tone: "run" };
}
