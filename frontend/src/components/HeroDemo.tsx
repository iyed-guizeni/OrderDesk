import { useEffect, useRef, useState } from "react";

// The hero's looping story: one order email from the demo pack becomes a draft quotation. Every name, code and price
// is the demo's real data (Rivalia pack): "comme la dernière fois" is what the Resolver agent finds in SO-1042, and the
// total is above Léa's approval limit, so Marc approves.

/** arrive → read → match → wait for approval → approved; how long each phase stays on screen (ms). */
const PHASE_MS = [1300, 1900, 2300, 1900, 3600];
const LAST = PHASE_MS.length - 1;

const RAIL: { label: string; kind: string }[] = [
  { label: "Read the email", kind: "llm" },
  { label: "Find the products", kind: "agent" },
  { label: "Your approval", kind: "you" },
  { label: "Draft in your ERP", kind: "erp" },
];

/** The current phase. Loops while the stage is on screen; stays on the last phase when motion is reduced. */
function usePhase(stage: React.RefObject<HTMLElement | null>): number {
  const reduced = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const [phase, setPhase] = useState(reduced ? LAST : 0);
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    const element = stage.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver((entries) => setVisible(entries.some((entry) => entry.isIntersecting)));
    observer.observe(element);
    return () => observer.disconnect();
  }, [stage]);

  useEffect(() => {
    if (reduced || !visible) return;
    const timer = window.setTimeout(() => setPhase((current) => (current + 1) % PHASE_MS.length), PHASE_MS[phase]);
    return () => window.clearTimeout(timer);
  }, [phase, reduced, visible]);

  return phase;
}

export function HeroDemo() {
  const stage = useRef<HTMLDivElement>(null);
  const phase = usePhase(stage);
  const step = Math.min(Math.max(phase - 1, 0), RAIL.length - 1); // the rail step lit in this phase
  const approved = phase === LAST;

  return (
    <figure className="stage" ref={stage} data-phase={phase}>
      <figcaption className="sr-only">
        An order email from a client becomes a draft quotation: the email is read, the products are found, a person
        approves, and the draft is saved in the ERP.
      </figcaption>
      <div className="stage-bar" aria-hidden="true">
        <span className="dots" />
        <span>Rivalia Distribution, demo company</span>
      </div>

      <div className="stage-body" aria-hidden="true">
        <article className="mail">
          <header>
            <b>Julien Martin</b>
            <span>Plomberie Durand</span>
          </header>
          <p className="subject">Commande</p>
          <p>Bonjour,</p>
          <p>
            merci de nous envoyer <mark className="m1">6 mitigeurs lavabo Arvea noir mat</mark> et{" "}
            <mark className="m2">4 colonnes Velona, comme la dernière fois</mark>.
          </p>
          <p>Cordialement, Julien</p>
        </article>

        <ol className="rail">
          {RAIL.map((item, index) => (
            <li
              key={item.label}
              className={`rail-step ${item.kind}`}
              data-state={phase === 0 ? "todo" : index < step || approved ? "done" : index === step ? "on" : "todo"}
            >
              {item.label}
            </li>
          ))}
        </ol>

        <article className="quote">
          <header>
            <b>Draft quotation</b>
            <span className={`stamp ${approved ? "ok" : "wait"}`}>
              {approved ? "Approved by Marc" : "Waiting for approval"}
            </span>
          </header>
          <table>
            <tbody>
              <tr className="q1">
                <td>
                  <code>FA21011</code>
                  Mitigeur lavabo Arvea, noir mat
                </td>
                <td>× 6</td>
                <td>954,00 €</td>
              </tr>
              <tr className="q2">
                <td>
                  <code>FV31010</code>
                  Colonne Velona, chrome
                  <small>same as last time: order SO-1042</small>
                </td>
                <td>× 4</td>
                <td>1 716,00 €</td>
              </tr>
            </tbody>
          </table>
          <footer>
            <span>Total excl. VAT</span>
            <b>2 670,00 €</b>
          </footer>
          <p className="saved">Saved as a draft in your ERP</p>
        </article>
      </div>
    </figure>
  );
}
