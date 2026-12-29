import { useState } from "react";

import type { EmailSummary } from "../api/types";
import { type InboxGroup, inboxStatus } from "../workflow/inbox";

type Filter = InboxGroup | "all";

const FILTERS: [Filter, string][] = [
  ["all", "All"],
  ["todo", "To do"],
  ["progress", "Working"],
  ["done", "Done"],
];

const time = (at: string) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** Every email the company received, coloured by where it stands; ticked once nothing is left to do. */
export function CompanyInbox({
  emails,
  focused,
  onFocus,
}: {
  emails: EmailSummary[];
  focused: number | null;
  onFocus: (emailId: number) => void;
}) {
  const [filter, setFilter] = useState<Filter>("all");
  const rows = emails.map((email) => ({ email, status: inboxStatus(email) }));
  const count = (group: Filter) => (group === "all" ? rows.length : rows.filter((r) => r.status.group === group).length);
  const shown = rows.filter((r) => filter === "all" || r.status.group === filter);

  return (
    <section className="desk cinbox" aria-labelledby="cinbox-title">
      <header>
        <h2 id="cinbox-title">Inbox</h2>
        <span className="role">orders, changes, questions</span>
      </header>
      <div className="filters" role="group" aria-label="Show">
        {FILTERS.map(([key, label]) => (
          <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
            {label} <span className="n">{count(key)}</span>
          </button>
        ))}
      </div>
      <ul className="citems">
        {shown.length === 0 && (
          <li className="empty">
            {emails.length === 0 ? "No email yet. Send one from the client mailbox." : "Nothing here with this filter."}
          </li>
        )}
        {shown.map(({ email, status }) => (
          <li key={email.email_id}>
            <button className={`t-${status.tone}`} aria-pressed={email.email_id === focused} onClick={() => onFocus(email.email_id)}>
              <span className="line1">
                <b>{email.from_name ?? email.from_address}</b>
                <time>{time(email.received_at)}</time>
              </span>
              <span className="subj">{email.subject ?? "(no subject)"}</span>
              <span className="line3">
                <span className={`st t-${status.tone}`}>
                  {status.tick && <span aria-hidden="true">✓ </span>}
                  {status.text}
                </span>
                {email.erp_quotation_id && <span className="q">{email.erp_quotation_id}</span>}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
