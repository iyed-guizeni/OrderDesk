"""The reply draft and human Send/Discard gate.

Nothing with a side effect runs before interrupt()."""

import logging
from collections.abc import Callable

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import ValidationError

from orderdesk.domain.reply import ReplyDecision, ReplyDraft, ReplyKind, ReplyText
from orderdesk.llm.client import AllProvidersFailed, ChatLike
from orderdesk.prompts.client_reply import build_system_prompt, build_user_prompt
from orderdesk.reply_text import (
    check_reply_decision,
    guess_language,
    render_reply_body,
    reply_subject,
    template_text,
    text_is_safe,
)
from orderdesk.workflow.router import is_quote_request
from orderdesk.workflow.state import WorkflowState

LOGGER = logging.getLogger(__name__)


def reply_kind(state: WorkflowState) -> tuple[ReplyKind, str | None]:
    """Which reply this run needs, and the reject reason for a rejection."""
    if state.approved_order is not None:
        if state.erp_quotation_id is None:
            raise ValueError("draft_reply needs a quotation id for confirmation")
        if state.change_kind == "amend":
            return "amended", None
        if state.change_kind == "cancel":
            return "cancelled", None
        return "confirmation", None
    if state.review_decision is not None and state.review_decision.notifies_client:
        if state.change_kind is not None:  # the client asked to change an order: that order stays as it was
            return "change_refused", None
        return "rejection", state.review_decision.reason
    if state.handoff is not None:
        return "acknowledgement", None
    if state.draft_order is not None and is_quote_request(state):
        return "quote", None
    raise ValueError("draft_reply needs an approved order, a notifying reject, a hand-off or a quote request")


def make_draft_reply_node(llm: ChatLike | None, profile: str) -> Callable[[WorkflowState], dict]:
    system_prompt = build_system_prompt(profile)

    def draft_reply(state: WorkflowState) -> dict:
        kind, reason = reply_kind(state)
        if llm is None:
            text = template_text(guess_language(state.email.body))
            drafted_by = "template"
        else:
            try:
                answer = llm.invoke(
                    [
                        SystemMessage(content=system_prompt),
                        HumanMessage(content=build_user_prompt(state.email, kind)),
                    ]
                )
            except AllProvidersFailed:
                LOGGER.warning(
                    "reply drafted from template for tenant %s email %s (LLM failed)",
                    state.email.tenant_id,
                    state.email.email_id,
                )
                text = template_text(guess_language(state.email.body))
                drafted_by = "template"
            else:
                if not isinstance(answer, ReplyText) or not text_is_safe(answer):
                    LOGGER.warning(
                        "reply drafted from template for tenant %s email %s (invalid or unsafe answer)",
                        state.email.tenant_id,
                        state.email.email_id,
                    )
                    language = answer.language if isinstance(answer, ReplyText) else guess_language(state.email.body)
                    text = template_text(language)
                    drafted_by = "template"
                else:
                    text = answer
                    drafted_by = "llm"

        return {
            "reply_draft": ReplyDraft(
                kind=kind,
                language=text.language,
                subject=reply_subject(state.email.subject),
                body=render_reply_body(
                    kind,
                    text,
                    state.approved_order,
                    state.erp_quotation_id or (state.linked_order.order.order_id if state.linked_order else None),
                    reason,
                    quote=state.draft_order if kind == "quote" else None,
                    team=state.handoff.team if state.handoff is not None else None,
                    change=state.change_kind,
                ),
                drafted_by=drafted_by,
            )
        }

    return draft_reply


def make_reply_gate_node() -> Callable[[WorkflowState], dict]:
    def reply_gate(state: WorkflowState) -> dict:
        draft = state.reply_draft
        if draft is None:
            raise ValueError("the reply gate needs a reply draft")
        errors: list[str] = []
        while True:
            answer = interrupt({"kind": "reply", "reply": draft.model_dump(mode="json"), "errors": errors})
            try:
                decision = ReplyDecision.model_validate(answer)
            except ValidationError as exc:
                errors = [str(exc)]
                continue
            errors = check_reply_decision(decision)
            if not errors:
                return {"reply_decision": decision}

    return reply_gate
