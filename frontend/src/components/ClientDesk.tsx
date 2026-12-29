import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { Customer, EmailSummary, Language, PublicConfig, Sample, Sandbox, StoredReply } from "../api/types";
import { sentStatus } from "../workflow/inbox";

type Props = {
  sandbox: Sandbox;
  config: PublicConfig;
  samples: Sample[];
  emails: EmailSummary[];
  replies: Record<number, StoredReply>;
  unread: Set<number>;
  onRead: (emailId: number) => void;
  busy: boolean;
  onSent: (emailId: number, senderName: string) => void;
  onFollow: (emailId: number) => void; // open that email on the company desk
};

type Folder = "write" | "samples" | "inbox" | "sent";
type LanguageFilter = Language | "all";

const LANGUAGE_FILTERS: [LanguageFilter, string][] = [
  ["all", "All"],
  ["fr", "FR"],
  ["en", "EN"],
];

// Starting points for "Write an email". Synthetic wording, products from the demo catalogue.
const IDEAS: { label: string; subject: string; body: string }[] = [
  {
    label: "An order",
    subject: "Commande",
    body: "Bonjour,\nMerci de nous livrer 4 mitigeurs lavabo Arvea noir mat et 2 colonnes de douche Velona.\nCordialement",
  },
  { label: "Same as last time", subject: "Réassort", body: "Bonjour,\nLa même commande que la dernière fois, s'il vous plaît.\nMerci" },
  { label: "A price request", subject: "Price request", body: "Hello,\nCould you send us a price for 10 Velona hand showers?\nThanks" },
  {
    label: "A leak",
    subject: "Fuite mitigeur",
    body: "Bonjour,\nUn mitigeur bain-douche Arvea posé la semaine dernière fuit déjà chez notre client.\nCordialement",
  },
];

const time = (at: string) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** The visitor plays a client: a mail app with ready-made emails, their own email, the replies and what they sent. */
export function ClientDesk({ sandbox, config, samples, emails, replies, unread, onRead, busy, onSent, onFollow }: Props) {
  const [folder, setFolder] = useState<Folder>("samples");
  const [language, setLanguage] = useState<LanguageFilter>("all");
  const [chosen, setChosen] = useState<string | null>(null);
  const [openReply, setOpenReply] = useState<number | null>(null);
  const [openSent, setOpenSent] = useState<number | null>(null);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.customers().then(setCustomers).catch(() => setCustomers([]));
  }, []);

  const shown = samples.filter((s) => language === "all" || s.language === language);
  const sample = shown.find((s) => s.key === chosen) ?? shown[0];
  const received = emails.flatMap((email) => {
    const r = replies[email.email_id];
    return r ? [r] : [];
  });
  const reply = received.find((r) => r.email_id === openReply) ?? received[0];
  const sent = emails.find((email) => email.email_id === openSent) ?? emails[0];
  const client = customers.find((c) => c.email === sender) ?? customers[0];
  const canWrite = client !== undefined && text.trim().length > 0 && text.length <= config.max_email_chars;

  // Opening the inbox reads the reply shown first.
  useEffect(() => {
    if (folder === "inbox" && reply && unread.has(reply.email_id)) onRead(reply.email_id);
  }, [folder, reply, unread, onRead]);

  async function send(kind: "sample" | "text") {
    setSending(true);
    setError(null);
    try {
      if (kind === "sample" && sample) {
        onSent((await api.sendSample(sample.key)).email_id, sample.sender_name);
      } else if (kind === "text" && client && canWrite) {
        onSent((await api.sendText(client.email, subject.trim(), text)).email_id, client.name);
        setSubject("");
        setText("");
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setSending(false);
    }
  }

  const folders: { key: Folder; label: string; count?: number; fresh?: boolean }[] = [
    { key: "samples", label: "Ready-made emails", count: samples.length },
    { key: "inbox", label: "Inbox", count: unread.size || undefined, fresh: unread.size > 0 },
    { key: "sent", label: "Sent", count: emails.length || undefined },
  ];

  const notes = (
    <>
      {busy && <p className="note">OrderDesk is still working on an earlier email: a new one waits in the queue.</p>}
      {error && <p className="banner bad">{error}</p>}
    </>
  );

  return (
    <section className="mailapp" aria-label="Client mailbox">
      <nav className="folders" aria-label="Folders">
        <button className={`btn primary write ${folder === "write" ? "on" : ""}`} onClick={() => setFolder("write")}>
          Write an email
        </button>
        {folders.map((f) => (
          <button key={f.key} className="folder" aria-pressed={folder === f.key} onClick={() => setFolder(f.key)}>
            {f.label}
            {f.count !== undefined && <span className={`n ${f.fresh ? "fresh" : ""}`}>{f.count}</span>}
          </button>
        ))}
        <p className="note who-am-i">
          You write as one of the company's clients. The company's address is <b>{sandbox.mailbox}</b>.
        </p>
      </nav>

      {folder === "write" && (
        <div className="compose-pane">
          <h2>New email</h2>
          <p className="banner warn">
            Synthetic data only: the text goes to hosted AI models. No real names, addresses or customer details.
          </p>
          <div className="field">
            <span className="lbl">From</span>
            <div className="clients" role="radiogroup" aria-label="Send as">
              {customers.map((c) => (
                <button
                  key={c.email}
                  role="radio"
                  aria-checked={c.email === client?.email}
                  onClick={() => setSender(c.email)}
                >
                  <b>{c.name}</b>
                  <span>{c.email}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="field row">
            <span className="lbl">To</span>
            <span>{sandbox.mailbox}</span>
          </div>
          <label className="field">
            <span className="lbl">Subject</span>
            <input value={subject} maxLength={config.max_subject_chars} onChange={(e) => setSubject(e.target.value)} />
          </label>
          <label className="field">
            <span className="lbl">Message, in French or English</span>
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
          <div className="ideas" aria-label="Start from an idea">
            <span className="note">Start from:</span>
            {IDEAS.map((idea) => (
              <button
                key={idea.label}
                className="btn small"
                onClick={() => {
                  setSubject(idea.subject);
                  setText(idea.body);
                }}
              >
                {idea.label}
              </button>
            ))}
          </div>
          <div className="send-row">
            <button className="btn primary" onClick={() => void send("text")} disabled={sending || !canWrite}>
              {sending ? "Sending…" : `Send as ${client?.name ?? "client"}`}
            </button>
            {notes}
          </div>
        </div>
      )}

      {folder === "samples" && (
        <>
          <div className="mlist">
            <div className="mlist-head">
              <span>Ready-made emails</span>
              <div className="seg small" role="group" aria-label="Language">
                {LANGUAGE_FILTERS.map(([key, label]) => (
                  <button key={key} aria-pressed={language === key} onClick={() => setLanguage(key)}>
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <ul className="mitems">
              {shown.map((s) => (
                <li key={s.key}>
                  <button aria-pressed={s.key === sample?.key} onClick={() => setChosen(s.key)}>
                    <span className="line1">
                      <b>{s.sender_name}</b>
                      <span className="lang">{s.language.toUpperCase()}</span>
                    </span>
                    <span className="subj">{s.subject}</span>
                    <span className="peek">{s.body.split("\n").find((l) => l.trim() && !/^(bonjour|hello|hi)\b/i.test(l))}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <article className="reading">
            {sample ? (
              <>
                <h2>{sample.subject}</h2>
                <div className="hdr">
                  <span>From</span>
                  <span>
                    {sample.sender_name} &lt;{sample.sender}&gt;
                  </span>
                  <span>To</span>
                  <span>{sandbox.mailbox}</span>
                </div>
                <pre>{sample.body}</pre>
                <div className="send-row">
                  <button className="btn primary" onClick={() => void send("sample")} disabled={sending}>
                    {sending ? "Sending…" : `Send as ${sample.sender_name}`}
                  </button>
                  {notes}
                </div>
              </>
            ) : (
              <div className="empty">No ready-made email in this language.</div>
            )}
          </article>
        </>
      )}

      {folder === "inbox" && (
        <>
          <div className="mlist">
            <div className="mlist-head">
              <span>Inbox</span>
            </div>
            <ul className="mitems">
              {received.length === 0 && <li className="empty">No reply yet. The company's replies arrive here.</li>}
              {received.map((r) => (
                <li key={r.email_id}>
                  <button
                    aria-pressed={r.email_id === reply?.email_id}
                    className={unread.has(r.email_id) ? "unread" : ""}
                    onClick={() => {
                      setOpenReply(r.email_id);
                      onRead(r.email_id);
                    }}
                  >
                    <span className="line1">
                      <b>{sandbox.mailbox}</b>
                      <time>{time(r.decided_at ?? r.created_at)}</time>
                    </span>
                    <span className="subj">{r.subject}</span>
                    <span className="peek">{(r.final_body ?? r.draft_body).split("\n").find((l) => l.trim())}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <article className="reading">
            {reply ? (
              <>
                <h2>{reply.subject}</h2>
                <div className="hdr">
                  <span>From</span>
                  <span>{sandbox.mailbox}</span>
                  <span>Sent</span>
                  <span>{time(reply.decided_at ?? reply.created_at)}</span>
                </div>
                <pre>{reply.final_body ?? reply.draft_body}</pre>
                <div className="send-row">
                  <button className="btn" onClick={() => onFollow(reply.email_id)}>
                    See how the company handled it
                  </button>
                </div>
              </>
            ) : (
              <div className="empty">
                Nothing to read yet. Send an email, approve it on the company desk, and the reply lands here.
              </div>
            )}
          </article>
        </>
      )}

      {folder === "sent" && (
        <>
          <div className="mlist">
            <div className="mlist-head">
              <span>Sent</span>
            </div>
            <ul className="mitems">
              {emails.length === 0 && <li className="empty">Nothing sent yet.</li>}
              {emails.map((email) => {
                const status = sentStatus(email);
                return (
                  <li key={email.email_id}>
                    <button aria-pressed={email.email_id === sent?.email_id} onClick={() => setOpenSent(email.email_id)}>
                      <span className="line1">
                        <b>{email.from_name ?? email.from_address}</b>
                        <time>{time(email.received_at)}</time>
                      </span>
                      <span className="subj">{email.subject ?? "(no subject)"}</span>
                      <span className={`chip ${status.tone}`}>{status.text}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
          <article className="reading">
            {sent ? (
              <>
                <h2>{sent.subject ?? "(no subject)"}</h2>
                <div className="hdr">
                  <span>From</span>
                  <span>
                    {sent.from_name} &lt;{sent.from_address}&gt;
                  </span>
                  <span>To</span>
                  <span>{sandbox.mailbox}</span>
                  <span>Sent</span>
                  <span>{time(sent.received_at)}</span>
                  <span>Status</span>
                  <span>
                    <span className={`chip ${sentStatus(sent).tone}`}>{sentStatus(sent).text}</span>
                  </span>
                </div>
                <div className="send-row">
                  <button className="btn primary" onClick={() => onFollow(sent.email_id)}>
                    Follow it on the company desk
                  </button>
                  {replies[sent.email_id] && (
                    <button
                      className="btn"
                      onClick={() => {
                        setOpenReply(sent.email_id);
                        setFolder("inbox");
                      }}
                    >
                      Read the reply
                    </button>
                  )}
                </div>
              </>
            ) : (
              <div className="empty">Nothing sent yet. Pick a ready-made email, or write your own.</div>
            )}
          </article>
        </>
      )}
    </section>
  );
}
