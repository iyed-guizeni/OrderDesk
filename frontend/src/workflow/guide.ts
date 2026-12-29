// The guide strip: which of the four demo steps the visitor is on, and the one thing to do next. Pure, unit-tested.
import type { EmailSummary, Persona } from "../api/types";
import { money } from "./steps";

export type Guide = { step: 1 | 2 | 3 | 4; hint: string };

const isRunning = (email: EmailSummary) => email.job_status === "pending" || email.job_status === "running";

/** `emails` newest first, as the API lists them. `acting` is the persona the visitor acts as. */
export function guide(emails: EmailSummary[], acting: Persona | undefined): Guide {
  const review = emails.find((email) => email.workflow_status === "waiting_review");
  if (review) {
    if (acting?.role === "sales_assistant" && acting.approval_limit !== null) {
      return {
        step: 3,
        hint: `An order or a change waits for approval on the company desk. ${acting.name} approves up to ${money(acting.approval_limit)}: above that, submit it, then switch persona to approve.`,
      };
    }
    return { step: 3, hint: "An order or a change waits for approval on the company desk. Check the lines, then approve or reject." };
  }
  if (emails.some((email) => email.reply_status === "waiting")) {
    return { step: 3, hint: "The reply to the client is drafted. Edit it if you like, then send it or discard it." };
  }
  if (emails.some(isRunning)) {
    return {
      step: 2,
      hint: "OrderDesk is working on it. Follow the envelope; click any step to see what it produced.",
    };
  }
  const newest = emails[0];
  if (!newest) {
    return { step: 1, hint: "Pick an email in the client mailbox, or write your own, and send it as the client." };
  }
  if (newest.job_status === "failed") {
    return { step: 1, hint: "That email could not be processed (the AI providers may be busy). Try another one." };
  }
  if (newest.reply_status === "sent") {
    return {
      step: 4,
      hint: "The reply is in the client inbox and the draft quotation in the ERP tab. Try another email, or change that order: send the amendment or cancellation sample.",
    };
  }
  return { step: 1, hint: "Done. Send another email, or write your own to test the workflow on your wording." };
}
