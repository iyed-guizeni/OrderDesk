import { useEffect, useRef, useState } from "react";

import type { EmailSummary, WorkflowEvent } from "../api/types";
import { boxOf } from "../workflow/layout";
import { KIND_TEXT, describe, runStatus, stepInfo } from "../workflow/steps";
import { Inspector } from "./Inspector";
import { WorkflowGraph } from "./WorkflowGraph";

type Props = {
  emails: EmailSummary[];
  focused: number | null;
  onFocus: (emailId: number) => void;
  events: WorkflowEvent[];
  historySeq: number;
};

function offset(event: WorkflowEvent, first: WorkflowEvent | undefined): string {
  if (!first) return "";
  const seconds = (new Date(event.at).getTime() - new Date(first.at).getTime()) / 1000;
  const minutes = Math.floor(seconds / 60);
  return `+${String(minutes).padStart(2, "0")}:${(seconds % 60).toFixed(1).padStart(4, "0")}`;
}

export function FlowDesk({ emails, focused, onFocus, events, historySeq }: Props) {
  const status = runStatus(events);
  const [inspected, setInspected] = useState<string | null>(null);
  const log = useRef<HTMLOListElement>(null);

  useEffect(() => setInspected(null), [focused]);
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
      {/* keyed by email: switching email resets the envelope instead of flying it across */}
      <WorkflowGraph
        key={focused ?? "none"}
        events={events}
        historySeq={historySeq}
        inspected={inspected}
        onInspect={setInspected}
      />
      <div className="legend">
        {Object.entries(KIND_TEXT).map(([kind, text]) => (
          <span key={kind} className={`k-${kind}`}>
            <i />
            {text.name}: {text.desc}
          </span>
        ))}
      </div>
      <div className="below">
        <ol className="log" ref={log} aria-label="Event log">
          {events.length === 0 && <li className="empty-log">No events yet. Send an email from the client mailbox.</li>}
          {events.map((event) => {
            const info = stepInfo(event.node);
            const tool = event.type === "tool_call";
            const node = event.node;
            return (
              <li
                key={event.seq}
                className={`k-${info.kind} ${event.type}`}
                onClick={() => node && setInspected(boxOf(node))}
              >
                <time>{offset(event, events[0])}</time>
                <i />
                <span className={tool ? "tool" : ""}>
                  {tool && (
                    <span className="callno">
                      call {String(event.facts.call)} / {String(event.facts.max_calls)}{" "}
                    </span>
                  )}
                  {describe(event)}
                  {event.ms !== null && event.type === "node_finished" && <span className="ms"> · {event.ms} ms</span>}
                </span>
              </li>
            );
          })}
        </ol>
        <Inspector box={inspected} events={events} />
      </div>
    </section>
  );
}
