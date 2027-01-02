import type { WorkflowEvent } from "../api/types";
import { boxOf } from "../workflow/layout";
import { KIND_TEXT, llmCallText, stepInfo } from "../workflow/steps";

const NOTES: Record<string, string> = {
  handoff:
    "After-sales, unclear and other emails, and changes to a confirmed or unknown order, go to a colleague: the model " +
    "writes an internal note (team, priority, summary, the order found), and the client gets an acknowledgement a " +
    "person sends.",
  link:
    "Plain code looks for an order id or the client's PO number in the email, among this client's orders. " +
    "One match: found. None or several: the Linker agent looks.",
  link_agent:
    "Read-only tools bound to this client (list orders, get one order, find orders with a product), at most 8 calls. " +
    "Code checks its answer: the order must be this client's and cited in the evidence.",
  read_changes:
    "Only a draft quotation is changed. The model reads the change as line numbers and product words; code finds " +
    "the products and the prices, and a person approves before the ERP is touched.",
  quote_request:
    "A request for prices: the same extraction as an order. Prices come from the ERP, the priced reply waits for a " +
    "person to send it, and nothing is written to the ERP.",
};

/** What one step received and produced in this run: its events, with their whitelisted facts. */
export function Inspector({ box, events }: { box: string | null; events: WorkflowEvent[] }) {
  if (box === null) {
    return (
      <div className="insp">
        <h3>Inspector</h3>
        <p>Click a step in the graph or a line in the log to see what it produced and how long it took.</p>
      </div>
    );
  }
  const info = stepInfo(box);
  const here = events.filter((event) => event.node !== null && boxOf(event.node) === box);
  const modelCalls = here.filter((event) => event.type === "llm_call");
  const mine = here.map(({ type, node, facts, ms, at }) => ({ type, node, ...(ms !== null ? { ms } : {}), at, facts }));
  return (
    <div className="insp">
      <h3 className={`k-${info.kind}`}>
        <span>{info.label}</span>
        <span className="pill">{KIND_TEXT[info.kind].name}</span>
      </h3>
      <p>{KIND_TEXT[info.kind].desc}</p>
      {NOTES[box] && <p>{NOTES[box]}</p>}
      {modelCalls.length > 0 && (
        <ul className="model-calls" aria-label="Model calls">
          {modelCalls.map((event) => (
            <li key={event.seq} className={event.facts.ok === false ? "failed" : ""}>
              {llmCallText(event.facts)}
            </li>
          ))}
        </ul>
      )}
      {mine.length ? <pre>{JSON.stringify(mine, null, 2)}</pre> : <p>Not reached in this run.</p>}
    </div>
  );
}
