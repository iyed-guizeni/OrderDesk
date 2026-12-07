import { useState } from "react";

import type { PersonaKey, Personas, Quotation, WorkflowEvent } from "../api/types";
import { ErpView } from "./ErpView";
import { ReplyPanel } from "./ReplyPanel";
import { ReviewPanel } from "./ReviewPanel";
import type { Task } from "./Workspace";

type Props = {
  tasks: Task[];
  events: WorkflowEvent[];
  quotations: Quotation[];
  personas: Personas | null;
  persona: PersonaKey;
  onChanged: () => void;
};

const taskKey = (task: Task) => `${task.gate}-${task.emailId}`;

/** The company side: the human gates (review, reply) and the ERP. */
export function CompanyDesk({ tasks, events, quotations, personas, persona, onChanged }: Props) {
  const [tab, setTab] = useState<"review" | "erp">("review");
  const [picked, setPicked] = useState<string | null>(null);
  const task = tasks.find((t) => taskKey(t) === picked) ?? tasks[0];
  const version = task ? events.filter((event) => event.email_id === task.emailId).length : 0;
  const acting = personas?.personas.find((p) => p.key === persona);

  return (
    <section className="desk" aria-labelledby="company-title">
      <header>
        <h2 id="company-title">Company</h2>
        <span className="role">You are {acting ? acting.name : "the sales team"}</span>
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "review"} onClick={() => setTab("review")}>
            To do{tasks.length > 0 && <span className="count">{tasks.length}</span>}
          </button>
          <button role="tab" aria-selected={tab === "erp"} onClick={() => setTab("erp")}>
            ERP view
          </button>
        </div>
      </header>
      <div className="body">
        {tab === "erp" && <ErpView quotations={quotations} />}
        {tab === "review" && (
          <>
            {tasks.length > 1 && (
              <div className="seg tasks" role="group" aria-label="Waiting for you">
                {tasks.map((t) => (
                  <button key={taskKey(t)} aria-pressed={t === task} onClick={() => setPicked(taskKey(t))}>
                    #{t.emailId} {t.gate === "review" ? "approval" : "reply"}
                  </button>
                ))}
              </div>
            )}
            {!task && (
              <div className="empty">
                Nothing waiting. Send an email from the client mailbox: OrderDesk stops here before anything reaches the ERP
                or the client.
              </div>
            )}
            {task && personas && task.gate === "review" && (
              <ReviewPanel
                key={taskKey(task)}
                emailId={task.emailId}
                persona={persona}
                personas={personas}
                version={version}
                onDecided={onChanged}
              />
            )}
            {task && task.gate === "reply" && (
              <ReplyPanel
                key={taskKey(task)}
                emailId={task.emailId}
                persona={persona}
                personaName={acting?.name ?? ""}
                onDecided={onChanged}
              />
            )}
          </>
        )}
      </div>
    </section>
  );
}
