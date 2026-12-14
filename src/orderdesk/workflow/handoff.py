"""The Hand-off node: emails OrderDesk does not process itself (triage, after-sales, other, and amendments or
cancellations of a confirmed or unknown order) get an internal note for the colleague who takes over.
A reply then acknowledges the email.

No ERP access and no side effect: the note is only kept in the state and shown to the company."""

import logging
from collections.abc import Callable

from langchain_core.messages import HumanMessage, SystemMessage

from orderdesk.domain.handoff import MAX_SUMMARY_CHARS, TEAM_FOR_LABEL, Handoff, HandoffNote
from orderdesk.llm.client import AllProvidersFailed, ChatLike
from orderdesk.prompts.handoff import build_system_prompt, build_user_prompt
from orderdesk.workflow.router import route_email
from orderdesk.workflow.state import WorkflowState

log = logging.getLogger(__name__)


def code_note(route: str, label: str) -> Handoff:
    """The note when no model is available: the label alone picks the team."""
    team = TEAM_FOR_LABEL.get(label, "sales") if route != "triage" else "sales"
    return Handoff(label=route, team=team, priority="normal", summary=None, written_by="code")


def order_facts(state: WorkflowState) -> dict:
    """What code knows about the order an amendment or a cancellation is about (empty for other emails)."""
    if state.linked_order is not None:
        order = state.linked_order.order
        return {"order_id": order.order_id, "order_state": order.state, "order_note": state.link_problem}
    if state.link_problem is not None:
        return {"order_note": state.link_problem}
    return {}


def order_context(facts: dict) -> str:
    if facts.get("order_id"):
        return f"{facts['order_id']} ({facts['order_state']})"
    if facts.get("order_note"):
        return f"not found: {facts['order_note']}"
    return "not applicable"


def make_handoff_node(llm: ChatLike | None, profile: str) -> Callable[[WorkflowState], dict]:
    system_prompt = build_system_prompt(profile)

    def handoff(state: WorkflowState) -> dict:
        if state.classification is None:
            raise ValueError("the hand-off needs a classification")
        route = route_email(state)  # "triage" for uncertain or mixed emails, otherwise the label
        label = state.classification.label
        facts = order_facts(state)
        if llm is None:
            return {"handoff": code_note(route, label).model_copy(update=facts)}
        try:
            prompt = build_user_prompt(state.email, route, order_context(facts))
            note = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=prompt)])
        except AllProvidersFailed:  # the note helps but is not essential: code writes a plain one
            log.warning(
                "hand-off note written by code for tenant %s email %s (LLM failed)",
                state.email.tenant_id,
                state.email.email_id,
            )
            return {"handoff": code_note(route, label).model_copy(update=facts)}
        if not isinstance(note, HandoffNote) or not note.summary.strip():
            log.warning(
                "hand-off note written by code for tenant %s email %s (invalid answer)",
                state.email.tenant_id,
                state.email.email_id,
            )
            return {"handoff": code_note(route, label).model_copy(update=facts)}
        summary = note.summary.strip()[:MAX_SUMMARY_CHARS]
        return {
            "handoff": Handoff(
                label=route, team=note.team, priority=note.priority, summary=summary, written_by="llm", **facts
            )
        }

    return handoff
