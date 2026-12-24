import { useState } from "react";

import { api } from "../api/client";
import type { PublicConfig, Sandbox } from "../api/types";
import { useTurnstile } from "../hooks/useTurnstile";
import { Privacy } from "./Privacy";

// The product page. Only true claims: what the product does today, no invented figures, clients or testimonials.
// Links and the legal notice come from /api/config (server configuration): a missing value hides its link or line.

type Kind = "code" | "llm" | "agent" | "you" | "erp";

/** The path of one order email, in the live graph's colours. */
const FLOW: { label: string; kind: Kind; kindText: string }[] = [
  { label: "Order email", kind: "code", kindText: "email, PDF, Excel" },
  { label: "Read the order", kind: "llm", kindText: "AI" },
  { label: "Find the products", kind: "agent", kindText: "code + agent" },
  { label: "Your approval", kind: "you", kindText: "your team" },
  { label: "Draft quotation", kind: "erp", kindText: "your ERP" },
];

const PROBLEMS = [
  "Orders arrive as free text, PDF purchase orders and spreadsheets, in French and English.",
  "Sales assistants retype every line into the ERP, and look up what “the same as last time” meant.",
  "Changes and cancellations come by email too, and must be matched to the right order.",
];

const FEATURES: { title: string; text: string }[] = [
  {
    title: "Reads every format",
    text: "Email body, PDF purchase orders and Excel or CSV files, in French and English. It records what the client wrote, line by line.",
  },
  {
    title: "Finds the right products",
    text: "Product codes, names, finishes and “same as last time”: code searches your catalogue first, an AI agent with read-only access looks into the client's past orders when needed.",
  },
  {
    title: "Handles changes and cancellations",
    text: "Finds the order the client means, reads what changes, and updates or cancels the draft after approval. Confirmed orders go to a colleague.",
  },
  {
    title: "Drafts the reply",
    text: "Confirmation, priced quote, change or refusal, in the client's language. Prices and codes are written by code from your ERP, never by the AI.",
  },
  {
    title: "Sorts everything else",
    text: "After-sales issues, invoices and unclear emails get a short internal note for the right team and an acknowledgement to the client.",
  },
  {
    title: "Learns your clients' words",
    text: "Once a person approves that “mitigeur noir” means a given product, the next email resolves it directly.",
  },
];

const STEPS: { title: string; text: string }[] = [
  { title: "An order email arrives", text: "From the mailbox, with or without attachments." },
  { title: "The AI reads it", text: "Is it an order, a change, a quote request? Which lines, which quantities?" },
  { title: "Code checks it", text: "Products, prices and the client's history come from your ERP." },
  { title: "A person approves", text: "Edit quantities, remove lines, approve or reject. Nothing is written before." },
  { title: "The draft is in your ERP", text: "A draft quotation, never a confirmed order, plus a reply ready to send." },
];

const TRUST = [
  "Nothing reaches your ERP without a person's approval, and only as a draft quotation.",
  "Approval limits per role, and four-eyes approval above a threshold.",
  "Every approval, change and refusal is recorded in an audit trail.",
  "The AI proposes, code verifies: product codes and prices always come from your ERP.",
  "Each company's data is isolated, down to the database.",
  "Works with Odoo; other ERPs connect through an adapter.",
];

const ADAPT = [
  "Your ERP: Odoo today, or another system through an adapter.",
  "Your catalogue, your clients and their order history.",
  "Your rules: who approves what, and up to which amount.",
  "Your teams and the tone of your replies.",
];

/** The product page with "Try the demo": no account, a private sandbox bound to this browser for 24 hours (ADR 36). */
export function Landing({ config, onReady }: { config: PublicConfig; onReady: (sandbox: Sandbox) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const captcha = useTurnstile(config.turnstile_site_key);
  const waitingForCaptcha = captcha.needed && captcha.token === null;
  const contact = config.contact_linkedin_url;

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
  const demoButton = (
    <button className="btn primary big" onClick={start} disabled={busy || waitingForCaptcha}>
      {demoLabel}
    </button>
  );
  const contactButton = contact && (
    <a className="btn big" href={contact} target="_blank" rel="noopener noreferrer">
      Adapt it to your business
    </a>
  );

  return (
    <main className="product">
      <header className="product-top">
        <span className="wordmark">OrderDesk</span>
        {contact && (
          <a href={contact} target="_blank" rel="noopener noreferrer">
            Contact
          </a>
        )}
      </header>

      <section className="hero">
        <p className="eyebrow">For B2B distributors and wholesalers</p>
        <h1>
          Order emails in.
          <br />
          Draft quotations out.
        </h1>
        <p className="lead">
          OrderDesk reads the orders your clients send by email, finds the products in your catalogue and prepares a
          draft quotation in your ERP. AI does the reading, code does the checking, and your team approves before
          anything is written.
        </p>
        <div className="cta">
          {demoButton}
          {contactButton}
        </div>
        <div ref={captcha.box} className="captcha" />
        {(error ?? captcha.error) && <p className="banner bad">{error ?? captcha.error}</p>}
        <p className="note">
          The demo needs no account: you get a private sandbox with a fictional company for 24 hours. You play the
          client, then approve as the company.
        </p>
        <ol className="flow" aria-label="The path of one order email">
          {FLOW.map((step) => (
            <li key={step.label} className={`flow-step ${step.kind}`}>
              <b>{step.label}</b>
              <span>{step.kindText}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="band">
        <h2>Orders still arrive by email</h2>
        <ul className="problems">
          {PROBLEMS.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      </section>

      <section className="band">
        <h2>What OrderDesk does</h2>
        <div className="features">
          {FEATURES.map((feature) => (
            <article key={feature.title} className="feature">
              <h3>{feature.title}</h3>
              <p>{feature.text}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="band">
        <h2>How it works</h2>
        <ol className="steps">
          {STEPS.map((step) => (
            <li key={step.title}>
              <b>{step.title}</b>
              <span>{step.text}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="band">
        <h2>Built for trust</h2>
        <ul className="checks">
          {TRUST.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>

      <section className="band adapt">
        <h2>Make it yours</h2>
        <p>The demo runs a fictional tap and shower distributor. For your company, OrderDesk is adapted to:</p>
        <ul className="checks">
          {ADAPT.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <div className="cta">
          {contactButton ?? demoButton}
          {contactButton && demoButton}
        </div>
      </section>

      <footer className="product-foot">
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
