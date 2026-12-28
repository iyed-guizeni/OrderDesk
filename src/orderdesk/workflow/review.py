"""The human-in-the-loop pause. LangGraph re-runs this node from its first line on every resume, and matches the
interrupt() calls to the resume values in order: nothing with a side effect may run before interrupt().

The answers, in a loop until one is accepted:
- approve / reject: checked by code (checks/order.py), then by the approval rules (checks/approval.py);
- submit: the changes are kept and the draft waits for someone else's decision (approval limit, four-eyes rule).
Each rerun replays the same answers in the same order, so the submitted draft is rebuilt the same way.

An amendment or a cancellation of a draft quotation is reviewed here too: the payload names the order ("change").
A cancellation takes no line changes: approving it cancels the whole draft, with the same approval rules.
"""

from collections.abc import Callable

from langgraph.types import interrupt
from pydantic import ValidationError

from orderdesk.catalogue.ports import ErpPort
from orderdesk.checks.approval import approval_problems
from orderdesk.checks.order import apply_decision
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.review import ReviewDecision
from orderdesk.workflow.state import WorkflowState

NO_CHANGES_ON_CANCEL = "a cancellation takes no line changes: approve or reject it"


def change_payload(state: WorkflowState) -> dict | None:
    """For an amendment or a cancellation: what is proposed, for which order (shown on the review screen)."""
    if state.change_kind is None or state.linked_order is None:
        return None
    linked = state.linked_order
    return {
        "kind": state.change_kind,
        "order": linked.order.model_dump(mode="json"),
        "found_by": linked.found_by,
        "evidence": linked.evidence,
    }


def _check_cancel(draft: DraftOrder, decision: ReviewDecision) -> tuple[DraftOrder | None, list[str]]:
    """A cancellation is approved as it is: the lines are the order being cancelled, not lines to write."""
    if decision.changes:
        return None, [NO_CHANGES_ON_CANCEL]
    return (None if decision.action == "reject" else draft), []


def make_review_node(erp: ErpPort) -> Callable[[WorkflowState], dict]:
    def review(state: WorkflowState) -> dict:
        draft = state.draft_order
        if draft is None:
            raise ValueError("Review needs a draft order")

        errors: list[str] = list(state.review_notice)  # e.g. sent back by write_draft: a duplicate appeared
        submitted_by: str | None = None
        change = change_payload(state)
        cancelling = state.change_kind == "cancel"
        while True:
            payload = {"kind": "review", "draft": draft.model_dump(mode="json"), "errors": errors}
            if change is not None:
                payload["change"] = change
            if submitted_by is not None:
                payload["submitted_by"] = submitted_by
            answer = interrupt(payload)
            try:
                decision = ReviewDecision.model_validate(answer)
            except ValidationError as exc:
                errors = [str(exc)]
                continue

            check = _check_cancel if cancelling else lambda d, dec: apply_decision(d, dec, erp)
            if decision.action == "submit":
                edited, errors = check(draft, decision.model_copy(update={"action": "approve"}))
                if not errors:
                    draft, submitted_by = edited, decision.reviewer
                continue

            approved, errors = check(draft, decision)
            if not errors and approved is not None:
                errors = approval_problems(decision, approved.total, submitted_by)
            if not errors:
                return {"review_decision": decision, "approved_order": approved, "review_notice": []}

    return review
