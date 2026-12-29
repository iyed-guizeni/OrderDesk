import { useState } from "react";

import type { EmailSummary, PersonaKey, Personas, Quotation, StoredReply } from "../api/types";
import { inboxStatus } from "../workflow/inbox";
import { AuditTrail } from "./AuditTrail";
import { ErpView } from "./ErpView";
import { ReplyPanel } from "./ReplyPanel";
import { ReviewPanel } from "./ReviewPanel";

type Tab = "approval" | "reply" | "erp" | "audit";

type Props = {
  email: EmailSummary | undefined; // the email picked in the inbox
  version: number; // how many events that email has: the panels reload when it moves
  replies: Record<number, StoredReply>;
  quotations: Quotation[];
  personas: Personas | null;
  persona: PersonaKey;
  onChanged: () => void;
};

const TABS: [Tab, string][] = [
  ["approval", "Approval"],
  ["reply", "Reply"],
  ["erp", "ERP"],
  ["audit", "Audit"],
];

/** The selected email's human gates (approval, reply), the demo ERP and the audit trail. */
export function CompanyDesk({ email, version, replies, quotations, personas, persona, onChanged }: Props) {
  const gate = email?.workflow_status === "waiting_review" ? "approval" : email?.reply_status === "waiting" ? "reply" : null;
  const auto: Tab = gate ?? (email?.reply_status === "sent" ? "reply" : "approval");
  // The visitor's tab choice holds until the email or its gate changes; then the tab follows the work.
  const key = `${email?.email_id ?? "none"}-${gate ?? "none"}`;
  const [choice, setChoice] = useState<{ key: string; tab: Tab } | null>(null);
  const tab = choice?.key === key ? choice.tab : auto;
  const acting = personas?.personas.find((p) => p.key === persona);

  return (
    <section className="desk details" aria-labelledby="details-title">
      <header>
        <h2 id="details-title">{email ? `Email #${email.email_id}` : "Details"}</h2>
        {email && <span className={`st t-${inboxStatus(email).tone}`}>{inboxStatus(email).text}</span>}
        <div className="tabs" role="tablist">
          {TABS.map(([t, label]) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setChoice({ key, tab: t })}>
              {label}
              {gate === t && <span className="count">1</span>}
            </button>
          ))}
        </div>
      </header>
      <div className="body">
        {tab === "erp" && <ErpView quotations={quotations} />}
        {tab !== "erp" && !email && (
          <div className="empty">
            Nothing selected. Send an email from the client mailbox: OrderDesk stops here before anything reaches the ERP or
            the client.
          </div>
        )}
        {tab === "approval" && email && personas && gate === "approval" && (
          <ReviewPanel
            key={`review-${email.email_id}`}
            emailId={email.email_id}
            persona={persona}
            personas={personas}
            version={version}
            onDecided={onChanged}
          />
        )}
        {tab === "approval" && email && gate !== "approval" && (
          <div className="empty">
            {approvalNote(email)}
            {email.erp_quotation_id && ` The draft quotation ${email.erp_quotation_id} is in the ERP tab.`}
          </div>
        )}
        {tab === "reply" && email && gate === "reply" && (
          <ReplyPanel
            key={`reply-${email.email_id}`}
            emailId={email.email_id}
            persona={persona}
            personaName={acting?.name ?? ""}
            onDecided={onChanged}
          />
        )}
        {tab === "reply" && email && gate !== "reply" && <SentReply email={email} reply={replies[email.email_id]} />}
        {tab === "audit" && email && <AuditTrail emailId={email.email_id} version={version} />}
      </div>
    </section>
  );
}

function approvalNote(email: EmailSummary): string {
  const status = inboxStatus(email);
  if (status.group === "progress") return "OrderDesk is still working on this email. If it needs a person, it stops here.";
  if (email.workflow_status === "approved") return "Approved.";
  if (email.workflow_status === "rejected") return "Rejected: nothing was written to the ERP.";
  if (email.job_status === "failed") return "This email could not be processed (the AI providers may be busy).";
  return "Nothing to approve: this email did not need an order decision.";
}

function SentReply({ email, reply }: { email: EmailSummary; reply: StoredReply | undefined }) {
  if (email.reply_status === "discarded") return <div className="empty">The reply was discarded: the client got nothing.</div>;
  if (email.reply_status !== "sent") return <div className="empty">No reply drafted yet.</div>;
  if (!reply) return <div className="empty">Loading the reply…</div>;
  return (
    <div className="reply">
      <div className="kv">
        <span>Subject</span>
        <span>{reply.subject}</span>
        <span>Sent by</span>
        <span>{reply.decided_by ?? "the sales team"}</span>
      </div>
      <pre className="sent-body">{reply.final_body ?? reply.draft_body}</pre>
      <p className="note">The client finds it in the client mailbox inbox.</p>
    </div>
  );
}
