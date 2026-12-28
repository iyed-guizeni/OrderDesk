from typing import Literal

from pydantic import BaseModel

from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.draft import DraftOrder
from orderdesk.domain.email import EmailContext
from orderdesk.domain.extraction import ExtractedOrder
from orderdesk.domain.grounding import GroundingIssue
from orderdesk.domain.handoff import Handoff
from orderdesk.domain.orders import ChangeKind, LineMark, LinkedOrder
from orderdesk.domain.reply import ReplyDecision, ReplyDraft
from orderdesk.domain.resolution import ResolvedOrder
from orderdesk.domain.review import ReviewDecision


class WorkflowState(BaseModel):
    email: EmailContext
    classification: EmailClassification | None = None
    extracted_order: ExtractedOrder | None = None
    grounding_issues: list[GroundingIssue] = []  # what Extract wrote that we cannot find in the email
    resolved_order: ResolvedOrder | None = None
    draft_order: DraftOrder | None = None
    review_decision: ReviewDecision | None = None
    approved_order: DraftOrder | None = None
    review_notice: list[str] = []  # why the order came back to review (e.g. a duplicate written while it waited)
    erp_quotation_id: str | None = None
    erp_action: Literal["created", "amended", "cancelled"] | None = None  # what write_draft did to the quotation
    learned_aliases: int = 0
    forgotten_aliases: int = 0
    reply_draft: ReplyDraft | None = None
    reply_decision: ReplyDecision | None = None
    handoff: Handoff | None = None  # emails a colleague takes over (no order written)
    # amendments and cancellations
    linked_order: LinkedOrder | None = None  # the client's order the email is about
    link_needs_agent: bool = False  # code found no single order, but the client has orders: ask the Linker agent
    link_problem: str | None = None  # why OrderDesk does not change the order itself (shown in the hand-off note)
    change_kind: ChangeKind | None = None  # what is proposed for the linked DRAFT: amend it or cancel it
    change_marks: list[LineMark] = []  # amend: per extracted line, kept / changed / added (shown at review)
