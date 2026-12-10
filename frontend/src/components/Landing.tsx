import { useState } from "react";

import { api } from "../api/client";
import type { PublicConfig, Sandbox } from "../api/types";
import { useTurnstile } from "../hooks/useTurnstile";
import { Privacy } from "./Privacy";

/** "Try the demo": no account, a private sandbox bound to this browser for 24 hours (ADR 36). */
export function Landing({ config, onReady }: { config: PublicConfig; onReady: (sandbox: Sandbox) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const captcha = useTurnstile(config.turnstile_site_key);
  const waitingForCaptcha = captcha.needed && captcha.token === null;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      onReady(await api.createSandbox(captcha.token ?? undefined));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      captcha.reset(); // a token is valid once: get a fresh one for the next try
      setBusy(false);
    }
  }

  return (
    <main className="landing">
      <h1>OrderDesk</h1>
      <p className="lead">
        Order emails in, draft quotations out. An AI workflow reads the email, finds the products and checks the order.
        A person approves before anything reaches the ERP.
      </p>
      <ol className="landing-steps">
        <li>You play a client and send an order email, a prepared one or your own.</li>
        <li>You watch each step run live: code, model calls, an agent with read-only tools.</li>
        <li>You approve as the company, then send the drafted reply.</li>
      </ol>
      <div ref={captcha.box} className="captcha" />
      <button className="btn primary big" onClick={start} disabled={busy || waitingForCaptcha}>
        {busy ? "Preparing your sandbox…" : waitingForCaptcha && !captcha.error ? "Checking your browser…" : "Try the demo"}
      </button>
      {(error ?? captcha.error) && <p className="banner bad">{error ?? captcha.error}</p>}
      <p className="note">
        No account. You get a private sandbox with a fictional company, deleted after 24 hours. Synthetic data only: do
        not type real personal data.
      </p>
      <Privacy captcha={captcha.needed} />
    </main>
  );
}
