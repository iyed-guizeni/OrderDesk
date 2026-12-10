import { useEffect, useMemo, useState } from "react";

import { api } from "../api/client";
import type { PersonaKey, Personas, PublicConfig, Sample, Sandbox } from "../api/types";
import { useEventStream } from "../hooks/useEventStream";
import { useSandboxData } from "../hooks/useSandboxData";
import { guide } from "../workflow/guide";
import { ClientDesk } from "./ClientDesk";
import { CompanyDesk } from "./CompanyDesk";
import { FlowDesk } from "./FlowDesk";
import { Header } from "./Header";
import { Privacy } from "./Privacy";

export type Task = { emailId: number; gate: "review" | "reply" };

/** The three desks. State shared between them lives here; each desk owns its own details. */
export function Workspace({ sandbox, config, onGone }: { sandbox: Sandbox; config: PublicConfig; onGone: () => void }) {
  const { events, connected, historySeq } = useEventStream();
  const { emails, quotations, error, refresh } = useSandboxData(events.length);
  const [samples, setSamples] = useState<Sample[]>([]);
  const [personas, setPersonas] = useState<Personas | null>(null);
  const [persona, setPersona] = useState<PersonaKey>("lea");
  const [focus, setFocus] = useState<number | null>(null); // the email shown in the workflow desk

  useEffect(() => {
    api.samples().then(setSamples).catch(() => setSamples([]));
    api.personas().then(setPersonas).catch(() => setPersonas(null));
  }, []);

  // Follow the newest email unless the visitor picked one.
  const newest = emails[0]?.email_id ?? null; // the API lists the newest first
  const focused = focus ?? newest;
  const focusEvents = useMemo(() => events.filter((event) => event.email_id === focused), [events, focused]);

  const tasks: Task[] = useMemo(
    () =>
      emails.flatMap((email): Task[] => {
        if (email.workflow_status === "waiting_review") return [{ emailId: email.email_id, gate: "review" }];
        if (email.reply_status === "waiting") return [{ emailId: email.email_id, gate: "reply" }];
        return [];
      }),
    [emails],
  );

  const running = emails.some((email) => email.job_status === "pending" || email.job_status === "running");
  const { step, hint } = guide(
    emails,
    personas?.personas.find((p) => p.key === persona),
  );

  async function reset() {
    await api.deleteSandbox().catch(() => undefined);
    onGone();
  }

  return (
    <div className="page">
      <Header
        sandbox={sandbox}
        personas={personas}
        persona={persona}
        onPersona={setPersona}
        onReset={reset}
        connected={connected}
      />
      <ol className="guide" aria-label="Demo steps">
        {["Send an email as the client", "Watch OrderDesk process it", "Decide as the company"].map((text, index) => (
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
      <div className="desks">
        <ClientDesk
          sandbox={sandbox}
          config={config}
          samples={samples}
          emails={emails}
          busy={running}
          onSent={(emailId) => {
            setFocus(emailId);
            void refresh();
          }}
        />
        <FlowDesk emails={emails} focused={focused} onFocus={setFocus} events={focusEvents} historySeq={historySeq} />
        <CompanyDesk
          tasks={tasks}
          events={events}
          quotations={quotations}
          personas={personas}
          persona={persona}
          onChanged={refresh}
        />
      </div>
      <p className="foot">
        Real runs, nothing pre-computed: hosted models on free tiers, a read-only agent, and a demo ERP that holds only
        this sandbox's data. Synthetic data only.
      </p>
      <Privacy captcha={config.turnstile_site_key !== null} />
    </div>
  );
}
