// The desk the pinned story plays on (useHomeChoreography.story). The clients are the demo pack's fictional ones
// (Rivalia); the quotation is the same order as the hero's, so the page tells one story.

type Card = { kind: string; badge: string; from: string; subject: string; bars: number[] };

/** Six emails, the way clients really send them: an attachment, a spreadsheet, a one-liner, a change in a reply. */
export const CARDS: Card[] = [
  { kind: "pdf", badge: "PDF", from: "Plomberie Durand", subject: "BC_4471.pdf", bars: [82, 64, 70] },
  { kind: "xls", badge: "XLSX", from: "Bathhouse Supply", subject: "order_week_52.xlsx", bars: [90, 76, 58] },
  { kind: "mail", badge: "Email", from: "Showroom Lumière", subject: "“Same as last time, please.”", bars: [48] },
  { kind: "reply", badge: "Reply", from: "Plomberie Durand", subject: "Re: BC 4471, finalement en noir mat", bars: [74, 40] },
  { kind: "mail", badge: "Email", from: "Bathhouse Supply", subject: "Can you add 2 Velona columns?", bars: [66, 52] },
  { kind: "mail", badge: "Email", from: "Showroom Lumière", subject: "6 mitigeurs Arvea noir mat", bars: [88, 72, 60] },
];

/** Where each email lands on the pile (px from the desk's centre, degrees). */
export const PILE = [
  { x: -96, y: -92, r: -9 },
  { x: 84, y: -62, r: 7 },
  { x: -64, y: 36, r: 5 },
  { x: 100, y: 64, r: -6 },
  { x: -18, y: -14, r: -3 },
  { x: 22, y: 100, r: 9 },
];

/** The sorted column: one row per email. */
export const SORTED = CARDS.map((_, index) => ({ y: -165 + index * 64 }));

export function StoryPile() {
  return (
    <div className="pile" aria-hidden="true">
      {CARDS.map((card, index) => (
        <article key={card.subject} className={`pile-card k-${card.kind}`} style={{ zIndex: index + 1 }}>
          <header>
            <span className="badge">{card.badge}</span>
            <b>{card.from}</b>
            <span className="tag">Read</span>
          </header>
          <p>{card.subject}</p>
          <div className="bars">
            {card.bars.map((width, bar) => (
              <span key={bar} className="bar" style={{ width: `${width}%` }}>
                <i />
              </span>
            ))}
          </div>
        </article>
      ))}

      <article className="pile-quote">
        <header>
          <b>Draft quotation</b>
          <span className="pile-stamp wait">Waiting for approval</span>
          <span className="pile-stamp ok">Approved</span>
        </header>
        <p className="for">Plomberie Durand</p>
        <table>
          <tbody>
            <tr>
              <td>
                <code>FA21011</code> Mitigeur lavabo Arvea, noir mat
              </td>
              <td>× 6</td>
            </tr>
            <tr>
              <td>
                <code>FV31010</code> Colonne Velona, chrome
              </td>
              <td>× 4</td>
            </tr>
          </tbody>
        </table>
        <footer>
          <span>Total excl. VAT</span>
          <b>2 670,00 €</b>
        </footer>
        <p className="pile-saved">Saved as a draft in your ERP</p>
      </article>

      <article className="pile-reply">
        <span className="flap" />
        <b>Reply to Plomberie Durand</b>
        <span>Drafted in French, sent when you press Send</span>
      </article>
    </div>
  );
}
