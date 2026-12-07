import { useEffect, useRef } from "react";

import type { EmailSummary, WorkflowEvent } from "../api/types";
import { KIND_TEXT, describe, runStatus, stepInfo, stepStates } from "../workflow/steps";

const MAIN_PATH = ["classification", "new_order", "resolve", "validate", "review", "write_draft", "draft_reply", "reply_gate"];

type Props = {
  emails: EmailSummary[];
  focused: number | null;
  onFocus: (emailId: number) => void;
  events: WorkflowEvent[];
};

function offset(event: WorkflowEvent, first: WorkflowEvent | undefined): string {
  if (!first) return "";
  const seconds = (new Date(event.at).getTime() - new Date(first.at).getTime()) / 1000;
  const minutes = Math.floor(seconds / 60);
  return `+${String(minutes).padStart(2, "0")}:${(seconds % 60).toFixed(1).padStart(4, "0")}`;
}

const SIDE_STEPS = ["choose", "resolve_agent", "learn"]; // on the order path, but only when needed

/** The steps the email went through, in order, then the order-path steps still ahead (none on another branch). */
function stepOrder(events: WorkflowEvent[]): string[] {
  const reached: string[] = [];
  for (const event of events) if (event.node && !reached.includes(event.node)) reached.push(event.node);
  const otherBranch = reached.some((node) => !MAIN_PATH.includes(node) && !SIDE_STEPS.includes(node));
  if (otherBranch) return reached;
  const furthest = Math.max(-1, ...reached.map((node) => MAIN_PATH.indexOf(node)));
  return [...reached, ...MAIN_PATH.slice(furthest + 1)];
}

export function FlowDesk({ emails, focused, onFocus, events }: Props) {
  const status = runStatus(events);
  const states = stepStates(events);
  const log = useRef<HTMLOListElement>(null);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [events.length]);

  return (
    <section className="desk" aria-labelledby="flow-title">
      <header>
        <h2 id="flow-title">OrderDesk workflow</h2>
        <div className={`status ${status.tone}`} role="status">
          <i />
          <span>{status.text}</span>
        </div>
        {emails.length > 1 && (
          <select className="pick" value={focused ?? ""} onChange={(e) => onFocus(Number(e.target.value))} aria-label="Email shown">
            {emails.map((email) => (
              <option key={email.email_id} value={email.email_id}>
                #{email.email_id} · {email.subject ?? "(no subject)"}
              </option>
            ))}
          </select>
        )}
      </header>
      <ol className="pipeline">
        {stepOrder(events).map((node) => {
          const info = stepInfo(node);
          const state = states[node] ?? "todo";
          return (
            <li key={node} className={`k-${info.kind} ${state}`}>
              <i />
              <span className="lbl">{info.label}</span>
              <span className="kind">{KIND_TEXT[info.kind].name}</span>
            </li>
          );
        })}
      </ol>
      <div className="legend">
        {Object.entries(KIND_TEXT).map(([kind, text]) => (
          <span key={kind} className={`k-${kind}`}>
            <i />
            {text.name}: {text.desc}
          </span>
        ))}
      </div>
      <ol className="log" ref={log} aria-label="Event log">
        {events.length === 0 && <li className="empty-log">No events yet for this email.</li>}
        {events.map((event) => {
          const info = stepInfo(event.node);
          const tool = event.type === "tool_call";
          return (
            <li key={event.seq} className={`k-${info.kind} ${event.type}`}>
              <time>{offset(event, events[0])}</time>
              <i />
              <span className={tool ? "tool" : ""}>
                {tool && <span className="callno">call {String(event.facts.call)} / {String(event.facts.max_calls)} </span>}
                {describe(event)}
                {event.ms !== null && event.type === "node_finished" && <span className="ms"> · {event.ms} ms</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
