import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { PersonaKey, StoredReply } from "../api/types";

type Props = { emailId: number; persona: PersonaKey; personaName: string; onDecided: () => void };

/** The second human gate: nothing reaches the client without a person. */
export function ReplyPanel({ emailId, persona, personaName, onDecided }: Props) {
  const [reply, setReply] = useState<StoredReply | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .reply(emailId)
      .then((stored) => {
        setReply(stored);
        setText(stored.draft_body);
      })
      .catch(() => setReply(null));
  }, [emailId]);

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

  if (reply === null) return <div className="empty">Loading the reply…</div>;
  return (
    <div className="reply">
      <div className="banner wait">Reply drafted, waiting for you to send it · email #{emailId}</div>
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
