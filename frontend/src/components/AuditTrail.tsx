import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { AuditEvent } from "../api/types";

const ACTION_TEXT: Record<AuditEvent["action"], string> = {
  submitted: "submitted changes",
  approved: "approved",
  rejected: "rejected",
  refused: "was refused",
  reply_sent: "sent the reply",
  reply_discarded: "discarded the reply",
};

/** Who decided what on this email (audit_events). */
export function AuditTrail({ emailId, version }: { emailId: number; version: number }) {
  const [events, setEvents] = useState<AuditEvent[]>([]);

  useEffect(() => {
    api.audit(emailId).then(setEvents).catch(() => setEvents([]));
  }, [emailId, version]);

  if (events.length === 0) return null;
  return (
    <div className="audit">
      <div className="eyebrow">Audit trail</div>
      <ol>
        {events.map((event, index) => (
          <li key={index}>
            <time>{new Date(event.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time>{" "}
            <b>{event.actor}</b>
            {event.role && <span className="note"> ({event.role.replace("_", " ")})</span>} {ACTION_TEXT[event.action]}
          </li>
        ))}
      </ol>
    </div>
  );
}
