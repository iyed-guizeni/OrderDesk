"""Write an approved draft quotation through the ERP writer port: create it (new order), replace its lines
(approved amendment of a draft) or cancel it (approved cancellation). Never a confirmed order: the writer refuses.

A new order is checked for duplicates ONE LAST TIME before it is created, inside writer.customer_lock():
Validate ran when the email arrived, but the same order may have been written since (two emails waiting for
review at the same time, or two approvals in the same instant). If a duplicate appeared, nothing is written:
the order goes back to review with the new warning, and the reviewer decides again (reject as duplicate, or
approve a warning they have now seen).
"""

import datetime
import logging
from collections.abc import Callable

from orderdesk.catalogue.ports import ErpPort, ErpWriter, OrderBook
from orderdesk.checks.duplicates import order_duplicates
from orderdesk.checks.order import to_quotation_request
from orderdesk.domain.draft import DraftOrder, OrderIssue
from orderdesk.workflow.state import WorkflowState
from orderdesk.workflow.validate import utc_today

LOGGER = logging.getLogger(__name__)


def _new_duplicates(approved: DraftOrder, found: list[OrderIssue]) -> list[OrderIssue]:
    """The duplicates the reviewer has not seen yet (a warning shown at review and approved stays approved)."""
    seen = {(issue.kind, issue.order_id) for issue in approved.order_issues}
    return [issue for issue in found if (issue.kind, issue.order_id) not in seen]


def make_write_draft_node(
    writer: ErpWriter,
    erp: ErpPort | None = None,
    orders: OrderBook | None = None,
    today: Callable[[], datetime.date] = utc_today,
) -> Callable[[WorkflowState], dict]:
    """erp and orders: for the last duplicate check of a new order (None in old tests: no check)."""

    def create(state: WorkflowState, approved: DraftOrder) -> dict:
        request = to_quotation_request(approved, state.email.tenant_id, state.email.email_id)
        if erp is None or orders is None:
            return {"erp_quotation_id": writer.create_draft_quotation(request), "erp_action": "created"}
        with writer.customer_lock(request.customer_id):
            mine = writer.quotation_for_origin(request.origin)  # a retry after a crash: our own draft is no duplicate
            if mine is not None:
                return {"erp_quotation_id": mine, "erp_action": "created"}
            found = order_duplicates(approved, orders, erp, today())
            new = _new_duplicates(approved, found)
            if new:
                draft = state.draft_order or approved
                back = draft.model_copy(update={"order_issues": [*draft.order_issues, *new]})
                notice = [f"Not written to the ERP: {issue.detail}, written while this email waited." for issue in new]
                LOGGER.info(
                    "duplicate found before writing for tenant %s email %s: back to review",
                    state.email.tenant_id,
                    state.email.email_id,
                )
                return {"draft_order": back, "review_notice": notice, "review_decision": None, "approved_order": None}
            return {"erp_quotation_id": writer.create_draft_quotation(request), "erp_action": "created"}

    def write_draft(state: WorkflowState) -> dict:
        if state.approved_order is None:
            raise ValueError("write_draft needs an approved order")
        if state.change_kind is None:
            update = create(state, state.approved_order)
        else:
            request = to_quotation_request(state.approved_order, state.email.tenant_id, state.email.email_id)
            if state.linked_order is None:
                raise ValueError("an amendment or a cancellation needs the linked order")
            quotation_id = state.linked_order.order.order_id
            if state.change_kind == "amend":
                writer.update_draft_quotation(quotation_id, request.customer_id, request.lines)
                update = {"erp_quotation_id": quotation_id, "erp_action": "amended"}
            else:
                writer.cancel_draft_quotation(quotation_id, request.customer_id)
                update = {"erp_quotation_id": quotation_id, "erp_action": "cancelled"}
        if update.get("erp_quotation_id") is not None:
            LOGGER.info(
                "draft quotation %s %s for tenant %s email %s",
                update["erp_quotation_id"],
                update["erp_action"],
                state.email.tenant_id,
                state.email.email_id,
            )
        return update

    return write_draft


def after_write_draft(state: WorkflowState) -> str:
    """Back to review when a duplicate appeared before the write; otherwise on to learn."""
    return "review" if state.review_notice else "learn"
