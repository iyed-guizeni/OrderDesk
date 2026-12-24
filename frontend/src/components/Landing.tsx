import { useEffect, useRef, useState } from "react";

import { api } from "../api/client";
import type { PublicConfig, Sandbox } from "../api/types";
import { useTurnstile } from "../hooks/useTurnstile";
import { HeroDemo } from "./HeroDemo";
import { Privacy } from "./Privacy";
import { RouteShowcase } from "./RouteShowcase";

// The home page, told as a story. Only true claims: what the product does today, no invented figures or clients.
// Links and the legal notice come from /api/config (server configuration): a missing value hides its link or line.

/** The story, one sentence per scroll step: a claim, then its detail in a quieter tone. */
const STORY: [string, string][] = [
  ["Every morning, orders arrive by email.", "A PDF from one client, a spreadsheet from another, “the same as last time” from a third."],
  ["Someone retypes them, line by line.", "Looking up codes, finishes and past orders before the client calls back."],
  ["OrderDesk does the reading.", "AI reads the email. Code checks every product and price against your ERP."],
  ["Your team keeps the last word.", "Nothing reaches the ERP until someone approves it, and only as a draft."],
  ["The quotation is ready, and so is the reply.", "A draft in your ERP and an answer in the client's language."],
];

const TRUST: [string, string][] = [
  ["Approval limits", "per role, and a second person above a threshold."],
  ["An audit trail", "of every approval, change and refusal."],
  ["Your ERP", "Odoo today, other systems through an adapter."],
];

/** Lights the story sentence closest to the middle of the screen (checked once per frame while scrolling). */
function useActiveLine() {
  const lines = useRef<(HTMLParagraphElement | null)[]>([]);
  const [active, setActive] = useState(0);
  useEffect(() => {
    let frame = 0;
    function update() {
      frame = 0;
      const middle = window.innerHeight / 2;
      let best = 0;
      let bestDistance = Infinity;
      lines.current.forEach((line, index) => {
        if (!line) return;
        const box = line.getBoundingClientRect();
        const distance = Math.abs(box.top + box.height / 2 - middle);
        if (distance < bestDistance) [best, bestDistance] = [index, distance];
      });
      setActive(best);
    }
    function schedule() {
      if (!frame) frame = window.requestAnimationFrame(update);
    }
    update();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      window.cancelAnimationFrame(frame);
    };
  }, []);
  return { lines, active };
}

/** A section that rises into place the first time it scrolls into view (CSS does nothing when motion is reduced). */
function Reveal({ className, label, children }: { className: string; label?: string; children: React.ReactNode }) {
  const element = useRef<HTMLElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const target = element.current;
    if (!target || typeof IntersectionObserver === "undefined") {
      setShown(true);
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setShown(true);
          observer.disconnect();
        }
      },
      { threshold: 0.12, rootMargin: "0px 0px -8% 0px" },
    );
    observer.observe(target);
    return () => observer.disconnect();
  }, []);
  return (
    <section ref={element} className={`${className} reveal${shown ? " in" : ""}`} aria-label={label}>
      {children}
    </section>
  );
}

/** The home page with "Try the live demo": no account, a private sandbox bound to this browser for 24 hours (ADR 36). */
export function Landing({ config, onReady }: { config: PublicConfig; onReady: (sandbox: Sandbox) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const captcha = useTurnstile(config.turnstile_site_key);
  const waitingForCaptcha = captcha.needed && captcha.token === null;
  const contact = config.contact_linkedin_url;
  const story = useActiveLine();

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
      <button className="btn primary big" onClick={start} disabled={busy || waitingForCaptcha}>
        {demoLabel}
      </button>
      {contact && (
        <a className="btn big" href={contact} target="_blank" rel="noopener noreferrer">
          Contact the founder
        </a>
      )}
    </div>
  );

  return (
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
        <HeroDemo />
      </section>

      <section className="story" aria-label="The problem OrderDesk solves">
        {STORY.map(([claim, rest], index) => (
          <p
            key={claim}
            ref={(element) => {
              story.lines.current[index] = element;
            }}
            className={index === story.active ? "on" : undefined}
          >
            <span className="claim">{claim}</span> <span>{rest}</span>
          </p>
        ))}
      </section>

      <Reveal className="route-section" label="How each email is handled">
        <h2>Every email takes its own route.</h2>
        <p className="route-intro">
          Orders, price requests, changes and after-sales questions each follow a fixed path. AI reads, code checks,
          and a person approves.
        </p>
        <RouteShowcase />
      </Reveal>

      <Reveal className="trust" label="Built for trust">
        {TRUST.map(([title, text]) => (
          <p key={title}>
            <b>{title}</b> {text}
          </p>
        ))}
      </Reveal>

      <Reveal className="finale">
        <h2>Play the client. Then approve as the company.</h2>
        <p>A private sandbox with a fictional distributor. No account, deleted after 24 hours.</p>
        {buttons}
      </Reveal>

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
  );
}
