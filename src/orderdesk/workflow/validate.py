"""The Validate node: the resolved lines become the draft order a person reviews (no LLM).

For a NEW order it also looks for duplicates among the client's orders and drafts (checks/duplicates.py): the
same PO blocks approval, the same lines without a PO are a warning. Amendments and quotes skip it.
"""

import datetime
from collections.abc import Callable

from orderdesk.catalogue.ports import ErpPort, OrderBook
from orderdesk.checks.duplicates import order_duplicates
from orderdesk.checks.order import build_draft
from orderdesk.workflow.router import is_quote_request
from orderdesk.workflow.state import WorkflowState


def utc_today() -> datetime.date:
    return datetime.datetime.now(datetime.UTC).date()


def make_validate_node(
    erp: ErpPort,
    orders: OrderBook | None = None,
    today: Callable[[], datetime.date] = utc_today,
) -> Callable[[WorkflowState], dict]:
    """orders: the client's orders and drafts, for the duplicate check (default: erp, when it implements OrderBook)."""
    book = orders if orders is not None else erp

    def validate(state: WorkflowState) -> dict:
        if state.extracted_order is None or state.resolved_order is None:
            raise ValueError("Validate needs extracted and resolved orders")
        draft = build_draft(state.extracted_order, state.resolved_order, erp)
        if state.change_marks:  # an amendment: say which lines are kept, changed or added
            lines = [line.model_copy(update={"change": state.change_marks[line.line_index]}) for line in draft.lines]
            draft = draft.model_copy(update={"lines": lines})
        if state.change_kind is None and not is_quote_request(state):
            duplicates = order_duplicates(draft, book, erp, today())
            draft = draft.model_copy(update={"order_issues": [*draft.order_issues, *duplicates]})
        return {"draft_order": draft}

    return validate
