"""The checkpoint allowlist: every model stored in WorkflowState can be loaded back from Postgres."""

from orderdesk.db.checkpointer import STATE_TYPES
from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.email import EmailContext
from orderdesk.domain.extraction import ExtractedOrder, RequestedDate
from orderdesk.domain.resolution import ResolvedOrder
from orderdesk.domain.review import ReviewDecision
from orderdesk.workflow.state import WorkflowState


def test_every_state_model_and_nested_model_is_allowed() -> None:
    expected = {WorkflowState, EmailContext, EmailClassification, ExtractedOrder, RequestedDate, ResolvedOrder,
                DraftOrder, ReviewDecision}
    assert expected <= STATE_TYPES
