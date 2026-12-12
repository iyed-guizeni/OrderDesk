import type { WorkflowEvent } from "../api/types";
import { boxOf } from "../workflow/layout";
import { KIND_TEXT, stepInfo } from "../workflow/steps";

const NOTES: Record<string, string> = {
  handoff:
    "After-sales, amendments, cancellations, unclear and other emails go to a colleague: the model writes an internal " +
    "note (team, priority, summary), and the client gets an acknowledgement a person sends.",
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
  const mine = events
    .filter((event) => event.node !== null && boxOf(event.node) === box)
    .map(({ type, node, facts, ms, at }) => ({ type, node, ...(ms !== null ? { ms } : {}), at, facts }));
  return (
    <div className="insp">
      <h3 className={`k-${info.kind}`}>
        <span>{info.label}</span>
        <span className="pill">{KIND_TEXT[info.kind].name}</span>
      </h3>
      <p>{KIND_TEXT[info.kind].desc}</p>
      {NOTES[box] && <p>{NOTES[box]}</p>}
      {mine.length ? <pre>{JSON.stringify(mine, null, 2)}</pre> : <p>Not reached in this run.</p>}
    </div>
  );
}
