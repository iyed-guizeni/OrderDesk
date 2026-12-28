import { useEffect, useMemo, useState } from "react";

import { ApiError, api } from "../api/client";
import type {
  DraftLine,
  LineChange,
  OrderChange,
  PersonaKey,
  Personas,
  RejectReason,
  Review,
  ReviewResult,
} from "../api/types";
import { money } from "../workflow/steps";
import { AuditTrail } from "./AuditTrail";

type Edit = { quantity?: string; code?: string; remove?: boolean };

type Props = {
  emailId: number;
  persona: PersonaKey;
  personas: Personas;
  version: number; // changes when this email gets a new workflow event: reload
  onDecided: () => void;
};

/** Order issues shown as a warning: a person may still approve (mirrors WARNING_ONLY in domain/draft.py). */
const WARNING_ONLY = new Set(["possible_duplicate"]);

const ISSUE_TEXT: Record<string, string> = {
  no_product: "no product found",
  no_quantity: "no quantity",
  no_price: "no price in the ERP",
  discontinued: "discontinued",
  unit_differs: "unit differs from the ERP",
};

const REASONS: { value: RejectReason; text: string }[] = [
  { value: "duplicate", text: "Duplicate order" },
  { value: "not_an_order", text: "Not an order" },
  { value: "cannot_fulfil", text: "Cannot fulfil" },
  { value: "other", text: "Other" },
];

/** The changes the reviewer made, in the API's shape (only what differs from the draft). */
export function lineChanges(lines: DraftLine[], edits: Record<number, Edit>): LineChange[] {
  const changes: LineChange[] = [];
  for (const line of lines) {
    const edit = edits[line.line_index];
    if (!edit) continue;
    if (edit.remove) {
      changes.push({ line_index: line.line_index, remove: true });
      continue;
    }
    const change: LineChange = { line_index: line.line_index };
    const quantity = edit.quantity === undefined ? undefined : Number(edit.quantity);
    if (quantity !== undefined && Number.isFinite(quantity) && quantity > 0 && quantity !== line.quantity) {
      change.quantity = quantity;
    }
    const code = edit.code?.trim();
    if (code && code !== line.product?.code) change.code = code;
    if (change.quantity !== undefined || change.code !== undefined) changes.push(change);
  }
  return changes;
}

/** The total the reviewer will see after their changes (a changed code is priced by the server: unknown here). */
export function editedTotal(lines: DraftLine[], edits: Record<number, Edit>): { total: number; exact: boolean } {
  let total = 0;
  let exact = true;
  for (const line of lines) {
    const edit = edits[line.line_index] ?? {};
    if (edit.remove) continue;
    const quantity = edit.quantity !== undefined && Number(edit.quantity) > 0 ? Number(edit.quantity) : line.quantity;
    const codeChanged = edit.code?.trim() && edit.code.trim() !== line.product?.code;
    if (codeChanged || line.unit_price === null || quantity === null) {
      exact = false;
      continue;
    }
    total += quantity * line.unit_price;
  }
  return { total: Math.round(total * 100) / 100, exact };
}

/** For an amendment or a cancellation: which order, how it was found, and its lines today. */
/** An amendment's line: kept as it was, changed by the client, or added (the client's words are shown for the last two). */
const MARK_TEXT = { kept: "Kept", changed: "Changed", added: "Added" } as const;

function ChangeBox({ change }: { change: OrderChange }) {
  const order = change.order;
  return (
    <div className="change">
      <div className="eyebrow">
        {change.kind === "cancel" ? "Cancel" : "Change"} draft quotation {order.order_id}
        {order.client_ref && <> · client ref {order.client_ref}</>}
      </div>
      <div className="kv">
        <span>Found by</span>
        <span>
          {change.found_by === "agent" ? "the Linker agent, checked by code" : "a reference in the email"}
          <div className="ev">{change.evidence}</div>
        </span>
        <span>Today</span>
        <span>
          {order.lines.map((line, index) => (
            <div key={`${line.code}-${index}`}>
              {line.quantity} × {line.code} {line.name}
              {line.finish && <> · {line.finish}</>}
            </div>
          ))}
        </span>
      </div>
    </div>
  );
}

export function ReviewPanel({ emailId, persona, personas, version, onDecided }: Props) {
  const [review, setReview] = useState<Review | null>(null);
  const [edits, setEdits] = useState<Record<number, Edit>>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState<RejectReason>("other");
  const [notify, setNotify] = useState(true);

  const [movedOn, setMovedOn] = useState(false);

  useEffect(() => {
    let live = true;
    api
      .review(emailId)
      .then((next) => {
        if (!live) return;
        setReview(next);
        setMovedOn(false);
      })
      .catch((caught) => {
        if (!live) return;
        setReview(null);
        // 404: the workflow went past the review (approved a moment ago, maybe in another tab) while the task list
        // still showed it. Ask for a fresh list rather than waiting for a draft that will never come.
        if (caught instanceof ApiError && caught.status === 404) {
          setMovedOn(true);
          onDecided();
        }
      });
    return () => {
      live = false;
    };
  }, [emailId, version, onDecided]);

  useEffect(() => setEdits({}), [emailId]); // a refused decision keeps the edits, so the visitor can submit them

  const acting = personas.personas.find((p) => p.key === persona);
  const changes = useMemo(() => (review ? lineChanges(review.draft.lines, edits) : []), [review, edits]);
  const after = useMemo(() => (review ? editedTotal(review.draft.lines, edits) : { total: 0, exact: true }), [review, edits]);

  if (review === null) {
    return <div className="empty">{movedOn ? "This email is no longer waiting for review: updating…" : "Loading the draft…"}</div>;
  }

  const change = review.change ?? null;
  const cancelling = change?.kind === "cancel"; // approve or reject only: the lines are what gets cancelled

  const overLimit = acting?.approval_limit != null && after.total > acting.approval_limit;
  const fourEyes = after.total > personas.four_eyes_above;
  const ownSubmission = fourEyes && review.submitted_by === acting?.name && changes.length === 0;
  const mustSubmit = overLimit || (fourEyes && changes.length > 0) || ownSubmission;

  async function decide(action: () => Promise<ReviewResult>) {
    setBusy(true);
    setErrors([]);
    setNotice(null);
    try {
      const result = await action();
      if (result.outcome === "submitted") {
        setEdits({}); // the submitted draft now carries them
        setNotice(`Submitted by ${result.submitted_by}. Someone else must approve it now: switch persona to decide.`);
      } else if (result.outcome === "approved") {
        const done = cancelling ? "cancelled in" : change ? "changed in" : "is in";
        setNotice(`Approved. Draft quotation ${result.erp_quotation_id} ${done} the ERP; the reply is being drafted.`);
      }
      onDecided();
    } catch (caught) {
      if (caught instanceof ApiError && caught.errors.length) setErrors(caught.errors);
      else setErrors([caught instanceof Error ? caught.message : String(caught)]);
    } finally {
      setBusy(false);
    }
  }

  const setEdit = (index: number, patch: Edit) =>
    setEdits((current) => ({ ...current, [index]: { ...current[index], ...patch } }));

  const draft = review.draft;
  const waitingText = cancelling
    ? "Cancellation waiting for approval"
    : change
      ? "Change to an order waiting for approval"
      : "Order stored, waiting for approval";
  return (
    <div className="review">
      <div className="banner wait">
        {waitingText} · email #{emailId}
      </div>
      {change && <ChangeBox change={change} />}
      {review.submitted_by && (
        <div className="banner info">
          Changes submitted by <b>{review.submitted_by}</b>: they wait for someone else's approval.
        </div>
      )}
      {draft.order_issues.map((issue) => (
        <div key={`${issue.kind}-${issue.order_id ?? ""}`} className={`banner ${WARNING_ONLY.has(issue.kind) ? "warn" : "bad"}`}>
          {issue.detail}
          {WARNING_ONLY.has(issue.kind) && " You can still approve it if the client really orders it again."}
          {issue.kind === "po_already_used" && " Reject it as a duplicate, or ask the client."}
        </div>
      ))}
      {review.errors.length > 0 && errors.length === 0 && (
        <div className="banner bad">
          The last decision was refused:
          <ul>
            {review.errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="kv">
        <span>PO number</span>
        <span>{draft.po_number ?? "none"}</span>
      </div>
      <div className="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>{change ? "Line / product after the change" : "Client wrote / product"}</th>
              <th className="num">Qty</th>
              <th className="num">Total</th>
              <th aria-label="Remove" />
            </tr>
          </thead>
          <tbody>
            {draft.lines.map((line) => {
              const edit = edits[line.line_index] ?? {};
              return (
                <tr key={line.line_index} className={`${line.issues.length ? "flag" : ""} ${edit.remove ? "removed" : ""}`}>
                  <td>
                    {line.change && <span className={`mark ${line.change}`}>{MARK_TEXT[line.change]}</span>}
                    <span className="said">{line.change === "kept" ? line.raw_text : `"${line.raw_text}"`}</span>
                    <br />
                    {line.product ? (
                      <>
                        <b>{line.product.name}</b>
                        {line.product.finish && <> · {line.product.finish}</>}{" "}
                        <span className="code">
                          {line.product.code} · {money(line.unit_price)}
                        </span>
                      </>
                    ) : (
                      <input
                        className="code-in"
                        placeholder="product code"
                        aria-label={`Product code for line ${line.line_index + 1}`}
                        value={edit.code ?? ""}
                        onChange={(e) => setEdit(line.line_index, { code: e.target.value })}
                      />
                    )}
                    {line.evidence && <div className="ev">{line.evidence}</div>}
                    {line.issues.map((issue) => (
                      <div key={issue} className="issue">
                        {ISSUE_TEXT[issue] ?? issue}
                      </div>
                    ))}
                  </td>
                  <td className="num">
                    <input
                      className="qty"
                      type="number"
                      min="1"
                      step="1"
                      aria-label={`Quantity for line ${line.line_index + 1}`}
                      value={edit.quantity ?? line.quantity ?? ""}
                      disabled={edit.remove || cancelling}
                      onChange={(e) => setEdit(line.line_index, { quantity: e.target.value })}
                    />
                  </td>
                  <td className="num">{money(line.line_total)}</td>
                  <td>
                    <button
                      className="btn ghost small"
                      disabled={cancelling}
                      aria-pressed={Boolean(edit.remove)}
                      onClick={() => setEdit(line.line_index, { remove: !edit.remove })}
                    >
                      {edit.remove ? "Keep" : "Remove"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="total">
        <span>
          {cancelling ? "Total of the quotation to cancel" : "Total excl. VAT"}
          {changes.length > 0 && " after your changes"}
        </span>
        <span>
          {money(after.total)}
          {!after.exact && " + lines priced on approval"}
        </span>
      </div>

      {acting && mustSubmit && (
        <div className="banner warn">
          {overLimit && (
            <>
              {money(after.total)} is above {acting.name}'s approval limit ({money(acting.approval_limit)}).{" "}
            </>
          )}
          {!overLimit && fourEyes && changes.length > 0 && (
            <>Above {money(personas.four_eyes_above)}, whoever changes the order cannot also approve it (four-eyes). </>
          )}
          {ownSubmission && <>You submitted these changes: someone else must approve them (four-eyes). </>}
          {!ownSubmission && "Submit it for approval."}
        </div>
      )}

      {errors.length > 0 && (
        <div className="banner bad" role="alert">
          <ul>
            {errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        </div>
      )}
      {notice && <div className="banner ok">{notice}</div>}

      <div className="actions">
        <button
          className="btn primary"
          disabled={busy}
          onClick={() => decide(() => api.approve(emailId, persona, changes))}
          title={mustSubmit ? "The server will refuse it: try it to see the rule in action" : undefined}
        >
          {cancelling ? "Approve the cancellation" : "Approve"} as {acting?.name}
        </button>
        <button
          className="btn"
          disabled={busy || (changes.length === 0 && !overLimit)}
          onClick={() => decide(() => api.submit(emailId, persona, changes))}
        >
          Submit for approval
        </button>
        <button className="btn" disabled={busy} onClick={() => setRejecting((open) => !open)}>
          Reject…
        </button>
      </div>
      {rejecting && (
        <div className="reject">
          <label>
            Reason{" "}
            <select value={reason} onChange={(e) => setReason(e.target.value as RejectReason)}>
              {REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.text}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} /> Tell the client
          </label>
          <button className="btn danger" disabled={busy} onClick={() => decide(() => api.reject(emailId, persona, reason, notify))}>
            Reject as {acting?.name}
          </button>
        </div>
      )}
      <p className="note">
        The rules are checked by the server, not by this page: the buttons stay clickable so you can see a refusal.
      </p>
      <AuditTrail emailId={emailId} version={version} />
    </div>
  );
}
