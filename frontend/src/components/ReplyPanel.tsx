import { useEffect, useState } from "react";

import { ApiError, api } from "../api/client";
import type { Handoff, PersonaKey, StoredReply } from "../api/types";

const GATE_TEXT: Record<StoredReply["kind"], string> = {
  confirmation: "Confirmation drafted, waiting for you to send it",
  rejection: "Refusal drafted, waiting for you to send it",
  quote: "Priced reply drafted, waiting for you to send it",
  acknowledgement: "Handed to a colleague: the acknowledgement waits for you",
  amended: "Change confirmation drafted, waiting for you to send it",
  cancelled: "Cancellation confirmation drafted, waiting for you to send it",
  change_refused: "Change refused: the reply (the order stays as it was) waits for you",
};

const ORDER_STATES: Record<string, string> = { draft: "draft quotation", confirmed: "confirmed order", cancelled: "cancelled" };

const TEAM_NAMES: Record<Handoff["team"], string> = {
  sales: "Sales",
  after_sales: "After-sales",
  accounting: "Accounting",
  logistics: "Logistics",
  none: "Nobody (no action needed)",
};

/** The internal note: for the company only, never sent to the client. */
function HandoffNote({ note }: { note: Handoff }) {
  return (
    <div className="handoff">
      <div className="eyebrow">Internal note · not sent to the client</div>
      <div className="kv">
        <span>Team</span>
        <span>
          {TEAM_NAMES[note.team]}
          {note.priority === "urgent" && <span className="chip bad">urgent</span>}
        </span>
        <span>Why here</span>
        <span>{note.label === "triage" ? "unclear or mixed request" : note.label.replace(/_/g, " ")}</span>
        {note.order_id && (
          <>
            <span>Order</span>
            <span>
              {note.order_id} · {ORDER_STATES[note.order_state ?? ""] ?? note.order_state}
              {note.order_state === "confirmed" && " (OrderDesk never changes a confirmed order)"}
            </span>
          </>
        )}
        {note.order_note && (
          <>
            <span>OrderDesk</span>
            <span>{note.order_note}</span>
          </>
        )}
        <span>Summary</span>
        <span>{note.summary ?? "No summary: the model was unavailable, read the email."}</span>
      </div>
    </div>
  );
}

type Props = { emailId: number; persona: PersonaKey; personaName: string; onDecided: () => void };

/** The second human gate: nothing reaches the client without a person. */
export function ReplyPanel({ emailId, persona, personaName, onDecided }: Props) {
  const [reply, setReply] = useState<StoredReply | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [missing, setMissing] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .reply(emailId)
      .then((stored) => {
        if (!live) return;
        setReply(stored);
        setText(stored.draft_body);
      })
      .catch((caught) => {
        if (!live) return;
        setReply(null);
        // 404: the task list is out of date (no reply stored for this email): ask for a fresh one.
        if (caught instanceof ApiError && caught.status === 404) {
          setMissing(true);
          onDecided();
        }
      });
    return () => {
      live = false;
    };
  }, [emailId, onDecided]);

  async function decide(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      onDecided();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setBusy(false);
    }
  }

  if (reply === null) {
    return <div className="empty">{missing ? "This reply is no longer waiting: updating…" : "Loading the reply…"}</div>;
  }
  return (
    <div className="reply">
      <div className="banner wait">
        {GATE_TEXT[reply.kind]} · email #{emailId}
      </div>
      {reply.handoff && <HandoffNote note={reply.handoff} />}
      {reply.kind === "quote" && (
        <p className="note">Prices and codes come from the ERP, written by code. The model only wrote the greeting.</p>
      )}
      <div className="kv">
        <span>Subject</span>
        <span>{reply.subject}</span>
        <span>Drafted</span>
        <span>
          {reply.drafted_by === "llm" ? "by the model" : "from a template"}, in {reply.language.toUpperCase()}
        </span>
      </div>
      <label className="eyebrow" htmlFor="reply-text">
        Draft reply (you can edit it)
      </label>
      <textarea id="reply-text" value={text} onChange={(e) => setText(e.target.value)} />
      {error && <div className="banner bad">{error}</div>}
      <div className="actions">
        <button className="btn primary" disabled={busy || !text.trim()} onClick={() => decide(() => api.sendReply(emailId, persona, text))}>
          Send to client as {personaName}
        </button>
        <button className="btn" disabled={busy} onClick={() => decide(() => api.discardReply(emailId, persona))}>
          Discard
        </button>
      </div>
    </div>
  );
}
