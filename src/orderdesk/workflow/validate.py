"""The Validate node: the resolved lines become the draft order a person reviews (no LLM)."""

from collections.abc import Callable

from orderdesk.catalogue.ports import ErpPort
from orderdesk.checks.order import build_draft
from orderdesk.workflow.state import WorkflowState


def make_validate_node(erp: ErpPort) -> Callable[[WorkflowState], dict]:
    def validate(state: WorkflowState) -> dict:
        if state.extracted_order is None or state.resolved_order is None:
            raise ValueError("Validate needs extracted and resolved orders")
        draft = build_draft(state.extracted_order, state.resolved_order, erp)
        if state.change_marks:  # an amendment: say which lines are kept, changed or added
            lines = [line.model_copy(update={"change": state.change_marks[line.line_index]}) for line in draft.lines]
            draft = draft.model_copy(update={"lines": lines})
        return {"draft_order": draft}

    return validate
