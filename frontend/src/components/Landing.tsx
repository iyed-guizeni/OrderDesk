import { MotionConfig } from "motion/react";
import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import type { PublicConfig, Sandbox } from "../api/types";
import { useTurnstile } from "../hooks/useTurnstile";
import { HeroDemo } from "./HeroDemo";
import { HomeButton, HomeLink, TiltCard } from "./home/Interactive";
import { StoryPile } from "./home/storyPile";
import { useHomeChoreography } from "./home/useHomeChoreography";
import { Privacy } from "./Privacy";
import { RouteShowcase } from "./RouteShowcase";

// The home page, told as a story. Only true claims: what the product does today, no invented figures or clients.
// Links and the legal notice come from /api/config (server configuration): a missing value hides its link or line.

/** The story, one sentence per scroll step: a claim, then its detail in a quieter tone. */
const STORY: [string, string][] = [
  [
    "Every morning, the inbox fills with orders.",
    "A PDF from one client, a spreadsheet from another, “same as last time” from a third, and a change of finish buried in a reply. Every client writes in their own way, and none of it goes into the ERP as it is.",
  ],
  [
    "So someone retypes every line by hand.",
    "Looking up codes, finishes and the last order, checking each price, then answering the client. The day goes to typing instead of selling, and one wrong digit ships the wrong product.",
  ],
  ["OrderDesk does the reading.", "AI reads every email and attachment. Code checks each product and price against your ERP."],
  ["Your team keeps the last word.", "Nothing reaches the ERP until someone approves it, and only as a draft."],
  ["The quotation is ready, and so is the reply.", "A draft in your ERP and an answer in the client's language."],
];

/** The home page with "Try the live demo": no account, a private sandbox bound to this browser for 24 hours (ADR 36). */
export function Landing({ config, onReady }: { config: PublicConfig; onReady: (sandbox: Sandbox) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const captcha = useTurnstile(config.turnstile_site_key);
  const waitingForCaptcha = captcha.needed && captcha.token === null;
  const contact = config.contact_linkedin_url;
  const root = useRef<HTMLDivElement>(null);
  useHomeChoreography(root);

  useEffect(() => {
    document.body.classList.add("home-page"); // the home page's own white theme (styles.css)
    return () => document.body.classList.remove("home-page");
  }, []);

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

  const demoLabel = busy
    ? "Preparing your sandbox…"
    : waitingForCaptcha && !captcha.error
      ? "Checking your browser…"
      : "Try the live demo";
  const buttons = (
    <div className="cta">
      <HomeButton className="btn primary big" onClick={start} disabled={busy || waitingForCaptcha}>
        {demoLabel}
      </HomeButton>
      {contact && (
        <HomeLink className="btn big" href={contact} target="_blank" rel="noopener noreferrer">
          Contact the founder
        </HomeLink>
      )}
    </div>
  );

  return (
    <MotionConfig reducedMotion="user">
      {/* the smooth-scroll frame (ScrollSmoother, desktop only): without it, these are two plain blocks */}
      <div className="smooth-wrapper" ref={root}>
        <div className="smooth-content">
    <main className="home">
      <header className="home-top">
        <span className="wordmark">OrderDesk</span>
        {contact && (
          <a href={contact} target="_blank" rel="noopener noreferrer">
            Contact the founder
          </a>
        )}
      </header>

      <section className="hero">
        <div className="hero-grid" aria-hidden="true" />
        <div className="hero-glow" aria-hidden="true" />
        <div className="hero-copy">
          <h1>
            Order emails in.
            <br />
            Draft quotations out.
          </h1>
          <p className="lead">
            OrderDesk reads your clients' order emails and prepares the quotation in your ERP. Your team just approves.
          </p>
          {buttons}
          <div ref={captcha.box} className="captcha" />
          {(error ?? captcha.error) && <p className="banner bad">{error ?? captcha.error}</p>}
        </div>
        <div className="stage-wrap">
          <HeroDemo />
        </div>
      </section>

      <section className="story" aria-label="The problem OrderDesk solves">
        <div className="story-frame">
          <div className="story-text">
            <ol className="story-ticks" aria-hidden="true">
              {STORY.map(([claim]) => (
                <li key={claim}>
                  <i />
                </li>
              ))}
            </ol>
            <div className="story-copy">
              {STORY.map(([claim, rest]) => (
                <div className="chapter" key={claim}>
                  <p className="claim">{claim}</p>
                  <p className="rest">{rest}</p>
                </div>
              ))}
            </div>
          </div>
          <div className="story-desk">
            <StoryPile />
          </div>
        </div>
      </section>

      <section className="route-section" aria-label="How each email is handled">
        <h2 className="split-reveal">Every email takes its own route.</h2>
        <p className="route-intro fade-reveal">
          Orders, price requests, changes and after-sales questions each follow a fixed path. AI reads, code checks,
          and a person approves.
        </p>
        <RouteShowcase />
      </section>

      <section className="trust" aria-label="Built for trust">
        <h2 className="split-reveal">Nothing reaches your ERP without a person.</h2>
        <div className="trust-grid">
          <TiltCard index={0} className="trust-card">
            <h3>Approval limits</h3>
            <p>Per role, and a second person above a threshold.</p>
            <dl className="artifact limits">
              <dt>Sales assistant</dt>
              <dd>up to 1 000 €</dd>
              <dt>Sales manager</dt>
              <dd>any amount</dd>
              <dt>Above 1 000 €</dt>
              <dd>a second person</dd>
            </dl>
          </TiltCard>
          <TiltCard index={1} className="trust-card">
            <h3>An audit trail</h3>
            <p>Of every approval, change and refusal.</p>
            <ol className="artifact trail">
              <li>
                <b>Submitted</b> by the sales assistant
              </li>
              <li>
                <b>Approved</b> by the sales manager
              </li>
              <li>
                <b>Reply sent</b> to the client
              </li>
            </ol>
          </TiltCard>
          <TiltCard index={2} className="trust-card">
            <h3>Your ERP</h3>
            <p>Odoo today, other systems through an adapter.</p>
            <div className="artifact erps">
              <span>Odoo</span>
              <span>Demo ERP</span>
              <span className="next">Your system</span>
            </div>
          </TiltCard>
        </div>
      </section>

      <section className="finale">
        <div className="finale-grid" aria-hidden="true" />
        <h2 className="split-reveal">Play the client. Then approve as the company.</h2>
        <p className="fade-reveal">A private sandbox with a fictional distributor. No account, deleted after 24 hours.</p>
        {buttons}
      </section>

      <footer className="home-foot">
        <Privacy captcha={captcha.needed} />
        {(config.publisher_name || config.hosting_provider) && (
          <details className="privacy">
            <summary>Legal notice</summary>
            <ul>
              {config.publisher_name && (
                <li>
                  Publisher: {config.publisher_name}, as a personal portfolio project. OrderDesk is not a company and
                  sells nothing on this site.
                </li>
              )}
              {contact && (
                <li>
                  Contact:{" "}
                  <a href={contact} target="_blank" rel="noopener noreferrer">
                    LinkedIn
                  </a>
                </li>
              )}
              {config.hosting_provider && <li>Hosting: {config.hosting_provider}</li>}
              <li>The company, clients and products in the demo are fictional.</li>
            </ul>
          </details>
        )}
        {config.source_code_url && (
          <p className="note">
            For engineers:{" "}
            <a href={config.source_code_url} target="_blank" rel="noopener noreferrer">
              architecture, tests and code
            </a>
          </p>
        )}
      </footer>
    </main>
        </div>
      </div>
    </MotionConfig>
  );
}
