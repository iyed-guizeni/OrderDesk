"""The human-in-the-loop pause. LangGraph re-runs this node from its first line on every resume, and matches the
interrupt() calls to the resume values in order: nothing with a side effect may run before interrupt().

The answers, in a loop until one is accepted:
- approve / reject: checked by code (checks/order.py), then by the approval rules (checks/approval.py);
- submit: the changes are kept and the draft waits for someone else's decision (approval limit, four-eyes rule).
Each rerun replays the same answers in the same order, so the submitted draft is rebuilt the same way.
"""

from collections.abc import Callable

from langgraph.types import interrupt
from pydantic import ValidationError

from orderdesk.catalogue.ports import ErpPort
from orderdesk.checks.approval import approval_problems
from orderdesk.checks.order import apply_decision
from orderdesk.domain.review import ReviewDecision
from orderdesk.workflow.state import WorkflowState


def make_review_node(erp: ErpPort) -> Callable[[WorkflowState], dict]:
    def review(state: WorkflowState) -> dict:
        draft = state.draft_order
        if draft is None:
            raise ValueError("Review needs a draft order")

        errors: list[str] = []
        submitted_by: str | None = None
        while True:
            payload = {"kind": "review", "draft": draft.model_dump(mode="json"), "errors": errors}
            if submitted_by is not None:
                payload["submitted_by"] = submitted_by
            answer = interrupt(payload)
            try:
                decision = ReviewDecision.model_validate(answer)
            except ValidationError as exc:
                errors = [str(exc)]
                continue

            if decision.action == "submit":
                edited, errors = apply_decision(draft, decision.model_copy(update={"action": "approve"}), erp)
                if not errors:
                    draft, submitted_by = edited, decision.reviewer
                continue

            approved, errors = apply_decision(draft, decision, erp)
            if not errors and approved is not None:
                errors = approval_problems(decision, approved.total, submitted_by)
            if not errors:
                return {"review_decision": decision, "approved_order": approved}

    return review
