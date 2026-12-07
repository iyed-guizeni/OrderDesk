import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { EmailSummary, Sample, Sandbox, StoredReply } from "../api/types";

type Props = {
  sandbox: Sandbox;
  samples: Sample[];
  emails: EmailSummary[];
  busy: boolean;
  onSent: (emailId: number) => void;
};

export function emailStatus(email: EmailSummary): { text: string; tone: string } {
  if (email.job_status === "failed") return { text: "failed", tone: "bad" };
  if (email.reply_status === "sent") return { text: "replied", tone: "ok" };
  if (email.workflow_status === "waiting_review") return { text: "waiting for approval", tone: "wait" };
  if (email.reply_status === "waiting") return { text: "reply drafted", tone: "wait" };
  if (email.workflow_status === "approved") return { text: "approved", tone: "ok" };
  if (email.workflow_status === "rejected") return { text: "rejected", tone: "muted" };
  if (email.workflow_status === "finished") return { text: "handled", tone: "muted" };
  if (email.job_status === "pending") return { text: "queued", tone: "run" };
  return { text: "processing", tone: "run" };
}

/** The visitor plays a client: picks a prepared email, sends it, and later finds the company's reply here. */
export function ClientDesk({ sandbox, samples, emails, busy, onSent }: Props) {
  const [chosen, setChosen] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replies, setReplies] = useState<Record<number, StoredReply>>({});

  const sample = samples.find((s) => s.key === chosen) ?? samples[0];

  // Fetch each sent reply once: it is what the client receives.
  useEffect(() => {
    for (const email of emails) {
      if (email.reply_status === "sent" && replies[email.email_id] === undefined) {
        api
          .reply(email.email_id)
          .then((reply) => setReplies((known) => ({ ...known, [email.email_id]: reply })))
          .catch(() => undefined);
      }
    }
  }, [emails, replies]);

  async function send() {
    if (!sample) return;
    setSending(true);
    setError(null);
    try {
      const { email_id } = await api.sendSample(sample.key);
      onSent(email_id);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="desk" aria-labelledby="client-title">
      <header>
        <h2 id="client-title">Client mailbox</h2>
        <span className="role">You are the customer</span>
      </header>
      <div className="body">
        <div className="eyebrow">Pick an email</div>
        <div className="scen">
          {samples.map((s) => (
            <button key={s.key} aria-pressed={s.key === sample?.key} onClick={() => setChosen(s.key)}>
              <span className="t">
                {s.subject} <span className="w">{s.sender_name}</span>
              </span>
            </button>
          ))}
        </div>
        {sample && (
          <div className="mail">
            <div className="h">
              <span>From</span>
              <span>
                {sample.sender_name} &lt;{sample.sender}&gt;
              </span>
              <span>To</span>
              <span>{sandbox.mailbox}</span>
              <span>Subject</span>
              <span>{sample.subject}</span>
            </div>
            <pre>{sample.body}</pre>
          </div>
        )}
        <button className="btn primary" onClick={send} disabled={!sample || sending}>
          {sending ? "Sending…" : `Send as ${sample?.sender_name ?? "client"}`}
        </button>
        {busy && <p className="note">OrderDesk is still working on an earlier email: yours waits in the queue.</p>}
        {error && <p className="banner bad">{error}</p>}

        <div className="eyebrow">Inbox</div>
        <div className="inbox">
          {emails.length === 0 && <div className="empty">Nothing yet. Replies from the company will arrive here.</div>}
          {emails.map((email) => {
            const status = emailStatus(email);
            const reply = replies[email.email_id];
            return (
              <div key={email.email_id} className="m-group">
                {reply && (
                  <div className="m in">
                    <div className="s">From the company · {reply.subject}</div>
                    <pre>{reply.final_body ?? reply.draft_body}</pre>
                  </div>
                )}
                <div className="m">
                  <div className="s">Sent · {email.subject ?? "(no subject)"}</div>
                  <div className="meta">
                    #{email.email_id} · {new Date(email.received_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}{" "}
                    <span className={`chip ${status.tone}`}>{status.text}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}
