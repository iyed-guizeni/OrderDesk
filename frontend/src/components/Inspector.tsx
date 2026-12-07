import type { WorkflowEvent } from "../api/types";
import { boxOf } from "../workflow/layout";
import { KIND_TEXT, stepInfo } from "../workflow/steps";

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
  const info = box === "other_intents" ? { label: "Other intents", kind: "human" as const } : stepInfo(box);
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
      {box === "other_intents" && (
        <p>Amendments, cancellations, quote requests, after-sales and unclear emails go to a person for now.</p>
      )}
      {mine.length ? <pre>{JSON.stringify(mine, null, 2)}</pre> : <p>Not reached in this run.</p>}
    </div>
  );
}
