import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { api } from "../api/client";
import type { PersonaKey, Personas, PublicConfig, Sample, Sandbox } from "../api/types";
import { useEventStream } from "../hooks/useEventStream";
import { useReplies } from "../hooks/useReplies";
import { useSandboxData } from "../hooks/useSandboxData";
import { guide } from "../workflow/guide";
import { inboxStatus } from "../workflow/inbox";
import { money } from "../workflow/steps";
import { ClientDesk } from "./ClientDesk";
import { CompanyDesk } from "./CompanyDesk";
import { CompanyInbox } from "./CompanyInbox";
import { FlowDesk } from "./FlowDesk";
import { type Env, Header } from "./Header";
import { Privacy } from "./Privacy";

const STEPS = ["Send an email as the client", "Watch OrderDesk process it", "Decide as the company", "Read the reply as the client"];

/** Two sides of the same sandbox: the client's mailbox, and the company's desk (inbox, workflow, decisions). */
export function Workspace({ sandbox, config, onGone }: { sandbox: Sandbox; config: PublicConfig; onGone: () => void }) {
  const { events, connected, historySeq } = useEventStream();
  const { emails, quotations, error, refresh } = useSandboxData(events.length);
  const replies = useReplies(emails);
  const [samples, setSamples] = useState<Sample[]>([]);
  const [personas, setPersonas] = useState<Personas | null>(null);
  const [persona, setPersona] = useState<PersonaKey>("lea");
  const [env, setEnv] = useState<Env>("client");
  const [focus, setFocus] = useState<number | null>(null); // the email open on the company desk
  const [read, setRead] = useState<Set<number>>(new Set()); // replies the client has opened
  const [toast, setToast] = useState<string | null>(null); // who the visitor just wrote as
  const top = useRef<HTMLDivElement>(null);

  useEffect(() => {
    api.samples().then(setSamples).catch(() => setSamples([]));
    api.personas().then(setPersonas).catch(() => setPersonas(null));
  }, []);

  // Follow the newest email unless the visitor picked one.
  const newest = emails[0]?.email_id ?? null; // the API lists the newest first
  const focused = focus ?? newest;
  const email = emails.find((e) => e.email_id === focused);
  const focusEvents = useMemo(() => events.filter((event) => event.email_id === focused), [events, focused]);

  const unread = useMemo(
    () => new Set(Object.keys(replies).map(Number).filter((id) => !read.has(id))),
    [replies, read],
  );
  const onRead = useCallback((emailId: number) => setRead((known) => new Set(known).add(emailId)), []);
  const todo = emails.filter((e) => inboxStatus(e).group === "todo").length;
  const running = emails.some((e) => e.job_status === "pending" || e.job_status === "running");
  const acting = personas?.personas.find((p) => p.key === persona);
  const { step, hint } = guide(emails, acting);

  function switchTo(next: Env, emailId?: number) {
    setToast(null);
    if (emailId !== undefined) setFocus(emailId);
    setEnv(next);
    // Land on the workflow, not wherever the client mailbox was scrolled to.
    const smooth = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    requestAnimationFrame(() => top.current?.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" }));
  }

  async function reset() {
    await api.deleteSandbox().catch(() => undefined);
    onGone();
  }

  return (
    <div className="page">
      <Header
        sandbox={sandbox}
        env={env}
        onEnv={(next) => switchTo(next)}
        unread={unread.size}
        todo={todo}
        onReset={reset}
        connected={connected}
      />
      <ol className="guide" aria-label="Demo steps">
        {STEPS.map((text, index) => (
          <li key={text} className={step === index + 1 ? "on" : ""}>
            <b>{index + 1}</b>
            {text}
          </li>
        ))}
      </ol>
      <p className="hint" role="status">
        <b>Next</b> {hint}
      </p>
      {error && <p className="banner bad">Could not refresh: {error}</p>}
      <div ref={top} className="env-anchor" />

      {env === "client" ? (
        <ClientDesk
          sandbox={sandbox}
          config={config}
          samples={samples}
          emails={emails}
          replies={replies}
          unread={unread}
          onRead={onRead}
          busy={running}
          onSent={(emailId, senderName) => {
            switchTo("company", emailId);
            setToast(senderName);
            void refresh();
          }}
          onFollow={(emailId) => switchTo("company", emailId)}
        />
      ) : (
        <>
          {toast && (
            <div className="toast" role="status">
              <span>
                Sent as <b>{toast}</b>. You are now the company: follow the envelope through the workflow.
              </span>
              <button className="btn small" onClick={() => switchTo("client")}>
                Back to the client mailbox
              </button>
              <button className="x" aria-label="Close" onClick={() => setToast(null)}>
                ×
              </button>
            </div>
          )}
          {personas && (
            <div className="acting">
              <span className="eyebrow">Acting as</span>
              <div className="seg" role="group" aria-label="Acting as">
                {personas.personas.map((p) => (
                  <button key={p.key} aria-pressed={p.key === persona} onClick={() => setPersona(p.key)}>
                    {p.name}
                  </button>
                ))}
              </div>
              {acting && (
                <span className="role">
                  {acting.role === "sales_manager"
                    ? "sales manager, no limit"
                    : `sales assistant, approves up to ${money(acting.approval_limit)}`}
                </span>
              )}
            </div>
          )}
          <div className="company">
            <CompanyInbox emails={emails} focused={focused} onFocus={setFocus} />
            <FlowDesk email={email} events={focusEvents} historySeq={historySeq} />
            <CompanyDesk
              email={email}
              version={focusEvents.length}
              replies={replies}
              quotations={quotations}
              personas={personas}
              persona={persona}
              onChanged={refresh}
            />
          </div>
        </>
      )}
      <p className="foot">
        Real runs, nothing pre-computed: hosted models on free tiers, a read-only agent, and a demo ERP that holds only
        this sandbox's data. Synthetic data only.
      </p>
      <Privacy captcha={config.turnstile_site_key !== null} />
    </div>
  );
}
