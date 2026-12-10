import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { Customer, EmailSummary, Language, PublicConfig, Sample, Sandbox, StoredReply } from "../api/types";

type Props = {
  sandbox: Sandbox;
  config: PublicConfig;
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

type Mode = "samples" | "write";
type LanguageFilter = Language | "all";

const LANGUAGE_FILTERS: [LanguageFilter, string][] = [
  ["all", "All"],
  ["fr", "Français"],
  ["en", "English"],
];

/** The visitor plays a client: sends a prepared email or writes one, and later finds the company's reply here. */
export function ClientDesk({ sandbox, config, samples, emails, busy, onSent }: Props) {
  const [mode, setMode] = useState<Mode>("samples");
  const [language, setLanguage] = useState<LanguageFilter>("all");
  const [chosen, setChosen] = useState<string | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replies, setReplies] = useState<Record<number, StoredReply>>({});

  const shown = samples.filter((s) => language === "all" || s.language === language);
  const sample = shown.find((s) => s.key === chosen) ?? shown[0];
  const client = customers.find((c) => c.email === sender) ?? customers[0];
  const canWrite = client !== undefined && text.trim().length > 0 && text.length <= config.max_email_chars;

  useEffect(() => {
    api.customers().then(setCustomers).catch(() => setCustomers([]));
  }, []);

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
    setSending(true);
    setError(null);
    try {
      if (mode === "samples" && sample) {
        onSent((await api.sendSample(sample.key)).email_id);
      } else if (mode === "write" && client && canWrite) {
        onSent((await api.sendText(client.email, subject.trim(), text)).email_id);
        setSubject("");
        setText("");
      }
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
        <div className="seg wide" role="group" aria-label="Email to send">
          <button aria-pressed={mode === "samples"} onClick={() => setMode("samples")}>
            Prepared emails
          </button>
          <button aria-pressed={mode === "write"} onClick={() => setMode("write")}>
            Write your own
          </button>
        </div>
        {mode === "samples" ? (
          <>
            <div className="seg small" role="group" aria-label="Language">
              {LANGUAGE_FILTERS.map(([key, label]) => (
                <button key={key} aria-pressed={language === key} onClick={() => setLanguage(key)}>
                  {label}
                </button>
              ))}
            </div>
            <div className="scen">
              {shown.map((s) => (
                <button key={s.key} aria-pressed={s.key === sample?.key} onClick={() => setChosen(s.key)}>
                  <span className="t">
                    <span className="lang">{s.language.toUpperCase()}</span>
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
          </>
        ) : (
          <div className="compose">
            <p className="banner warn">
              Synthetic data only: the text goes to hosted AI models. No real names, addresses or customer details.
            </p>
            <label>
              <span>From (a client of the company)</span>
              <select value={client?.email ?? ""} onChange={(e) => setSender(e.target.value)}>
                {customers.map((c) => (
                  <option key={c.email} value={c.email}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>Subject</span>
              <input value={subject} maxLength={config.max_subject_chars} onChange={(e) => setSubject(e.target.value)} />
            </label>
            <label>
              <span>Your email, in French or English</span>
              <textarea
                rows={8}
                value={text}
                maxLength={config.max_email_chars}
                placeholder={"Bonjour,\nMerci de nous envoyer 2 mitigeurs lavabo Arvea noir mat.\nCordialement"}
                onChange={(e) => setText(e.target.value)}
              />
              <small className="count">
                {text.length.toLocaleString("en-GB")} / {config.max_email_chars.toLocaleString("en-GB")}
              </small>
            </label>
            <p className="note">Tip: name products by family and finish, give quantities, or ask for "the same as last time".</p>
          </div>
        )}
        <button
          className="btn primary"
          onClick={send}
          disabled={sending || (mode === "samples" ? !sample : !canWrite)}
        >
          {sending ? "Sending…" : `Send as ${(mode === "samples" ? sample?.sender_name : client?.name) ?? "client"}`}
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
