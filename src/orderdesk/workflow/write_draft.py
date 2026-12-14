"""Write an approved draft quotation through the ERP writer port: create it (new order), replace its lines
(approved amendment of a draft) or cancel it (approved cancellation). Never a confirmed order: the writer refuses."""

import logging
from collections.abc import Callable

from orderdesk.catalogue.ports import ErpWriter
from orderdesk.checks.order import to_quotation_request
from orderdesk.workflow.state import WorkflowState

LOGGER = logging.getLogger(__name__)


def make_write_draft_node(writer: ErpWriter) -> Callable[[WorkflowState], dict]:
    def write_draft(state: WorkflowState) -> dict:
        if state.approved_order is None:
            raise ValueError("write_draft needs an approved order")
        request = to_quotation_request(state.approved_order, state.email.tenant_id, state.email.email_id)
        if state.change_kind is None:
            quotation_id = writer.create_draft_quotation(request)
            action = "created"
        else:
            if state.linked_order is None:
                raise ValueError("an amendment or a cancellation needs the linked order")
            quotation_id = state.linked_order.order.order_id
            if state.change_kind == "amend":
                writer.update_draft_quotation(quotation_id, request.customer_id, request.lines)
                action = "amended"
            else:
                writer.cancel_draft_quotation(quotation_id, request.customer_id)
                action = "cancelled"
        LOGGER.info(
            "draft quotation %s %s for tenant %s email %s",
            quotation_id,
            action,
            state.email.tenant_id,
            state.email.email_id,
        )
        return {"erp_quotation_id": quotation_id, "erp_action": action}

    return write_draft
