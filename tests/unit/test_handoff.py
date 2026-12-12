"""The hand-off: an internal note (model, or code as a fallback) and the acknowledgement written around it."""

from orderdesk.domain.classification import EmailClassification
from orderdesk.domain.handoff import MAX_SUMMARY_CHARS, HandoffNote
from orderdesk.llm.client import AllProvidersFailed, DailyLimitReached
from orderdesk.prompts.handoff import build_user_prompt
from orderdesk.reply_text import render_reply_body, template_text
from orderdesk.workflow.events import node_facts
from orderdesk.workflow.handoff import make_handoff_node
from orderdesk.workflow.state import WorkflowState
from tests.factories import make_attachment, make_email
from tests.fakes import FakeLLM

LEAK = "Bonjour, la colonne de douche Velona livrée la semaine dernière fuit au niveau du raccord. Chantier bloqué."
NOTE = HandoffNote(
    summary="The Velona shower column delivered last week leaks at the connector; the site is blocked.",
    team="after_sales",
    priority="urgent",
)


def state(label: str = "after_sales", confidence: str = "high", also: list[str] | None = None) -> WorkflowState:
    classification = EmailClassification(
        evidence="fuit au niveau du raccord", label=label, confidence=confidence, also_contains=also or []
    )
    return WorkflowState(email=make_email(body=LEAK, subject="Fuite"), classification=classification)


def test_the_model_writes_the_note_for_the_colleague() -> None:
    update = make_handoff_node(FakeLLM(NOTE), "ACME")(state())

    note = update["handoff"]
    assert (note.label, note.team, note.priority, note.written_by) == ("after_sales", "after_sales", "urgent", "llm")
    assert note.summary == NOTE.summary


def test_an_uncertain_email_is_labelled_triage_in_the_prompt_and_the_note() -> None:
    llm = FakeLLM(NOTE)
    update = make_handoff_node(llm, "ACME")(state(confidence="low"))

    assert "OrderDesk's classification: triage" in llm.last_messages[1].content
    assert update["handoff"].label == "triage"


def test_when_every_provider_fails_code_writes_a_plain_note() -> None:
    for error in (AllProvidersFailed(["timeout"]), DailyLimitReached()):
        note = make_handoff_node(FakeLLM(error), "ACME")(state())["handoff"]
        assert (note.team, note.priority, note.summary, note.written_by) == ("after_sales", "normal", None, "code")


def test_an_empty_or_invalid_answer_falls_back_to_code() -> None:
    empty = HandoffNote(summary="  ", team="sales", priority="normal")
    for answer in (empty, "not a note"):
        assert make_handoff_node(FakeLLM(answer), "ACME")(state("other"))["handoff"].written_by == "code"


def test_a_long_summary_is_cut() -> None:
    long = HandoffNote(summary="x" * 1000, team="sales", priority="normal")
    assert len(make_handoff_node(FakeLLM(long), "ACME")(state())["handoff"].summary) == MAX_SUMMARY_CHARS


def test_the_prompt_has_no_sender_address_and_safe_attachment_names() -> None:
    email = make_email(body=LEAK, attachments=[make_attachment("<photo>.jpg", "image/jpeg")])
    prompt = build_user_prompt(email, "after_sales")

    assert "showroom@bains-and-co.example" not in prompt
    assert "Attachments: photo.jpg" in prompt


def test_the_browser_sees_team_and_priority_never_the_summary() -> None:
    update = make_handoff_node(FakeLLM(NOTE), "ACME")(state())
    facts = node_facts("handoff", update)

    assert facts == {"team": "after_sales", "priority": "urgent", "written_by": "llm"}


def test_the_acknowledgement_names_the_team_in_the_client_language() -> None:
    french = render_reply_body("acknowledgement", template_text("fr"), None, None, None, team="after_sales")
    english = render_reply_body("acknowledgement", template_text("en"), None, None, None, team="none")

    assert "transmis à notre service après-vente" in french
    assert "We have received your message." in english
