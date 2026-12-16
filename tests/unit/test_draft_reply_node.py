from orderdesk.domain.catalogue import Product
from orderdesk.domain.draft import DraftLine, DraftOrder
from orderdesk.domain.reply import ReplyText
from orderdesk.domain.review import ReviewDecision
from orderdesk.llm.client import AllProvidersFailed
from orderdesk.workflow.reply import make_draft_reply_node
from orderdesk.workflow.state import WorkflowState
from tests.factories import make_email
from tests.fakes import FakeLLM

PROFILE = "Synthetic commercial team"
PRODUCT = Product(code="PF60375", name="Mitigeur lavabo Profilo", family="Tap", finish="chrome", list_price=175.0)


def _approved() -> DraftOrder:
    return DraftOrder(
        customer_id=1,
        po_number="4471",
        lines=[
            DraftLine(
                line_index=0,
                raw_text="PF60375",
                quantity=5,
                unit="piece",
                product=PRODUCT,
                unit_price=175.0,
                line_total=875.0,
            )
        ],
        total=875.0,
    )


def test_confirmation_drafted_by_llm() -> None:
    email = make_email()
    state = WorkflowState(email=email, approved_order=_approved(), erp_quotation_id="DRAFT-0081")
    fake = FakeLLM(
        ReplyText(
            language="fr",
            opening="Bonjour Julien,\n\nMerci pour votre commande.",
            closing="Cordialement",
        )
    )
    update = make_draft_reply_node(fake, PROFILE)(state)
    reply = update["reply_draft"]
    assert reply.drafted_by == "llm"
    assert "DRAFT-0081" in reply.body
    assert reply.subject.startswith("Re: ")


def test_llm_text_with_digits_falls_back_to_template() -> None:
    state = WorkflowState(email=make_email(), approved_order=_approved(), erp_quotation_id="DRAFT-0081")
    fake = FakeLLM(ReplyText(language="fr", opening="Bonjour 123", closing="Cordialement"))
    reply = make_draft_reply_node(fake, PROFILE)(state)["reply_draft"]
    assert reply.drafted_by == "template"
    assert reply.language == "fr"


def test_llm_failure_falls_back_to_template_with_guessed_language() -> None:
    email = make_email(body="Bonjour merci pour votre commande cordialement")
    state = WorkflowState(email=email, approved_order=_approved(), erp_quotation_id="DRAFT-0081")
    fake = FakeLLM(AllProvidersFailed([]))
    reply = make_draft_reply_node(fake, PROFILE)(state)["reply_draft"]
    assert reply.drafted_by == "template"
    assert reply.language == "fr"


def test_no_llm_uses_template() -> None:
    state = WorkflowState(email=make_email(), approved_order=_approved(), erp_quotation_id="DRAFT-0081")
    reply = make_draft_reply_node(None, PROFILE)(state)["reply_draft"]
    assert reply.drafted_by == "template"


def test_prompt_has_no_sender_address() -> None:
    email = make_email(sender="private.synthetic@example.com")
    state = WorkflowState(email=email, approved_order=_approved(), erp_quotation_id="DRAFT-0081")
    fake = FakeLLM(ReplyText(language="en", opening="Hello", closing="Best regards"))
    make_draft_reply_node(fake, PROFILE)(state)
    rendered = " ".join(str(message.content) for message in fake.last_messages)
    assert "private.synthetic@example.com" not in rendered


def test_rejection_with_notify_drafts_a_refusal() -> None:
    email = make_email(body="Hello, please process this order", sender="client@example.com")
    decision = ReviewDecision(action="reject", reviewer="r", reason="cannot_fulfil")
    state = WorkflowState(email=email, review_decision=decision)
    reply = make_draft_reply_node(None, PROFILE)(state)["reply_draft"]
    assert reply.kind == "rejection"
    assert "cannot" not in reply.body.lower() or "Unfortunately" in reply.body


def test_draft_reply_without_approval_or_notify_raises() -> None:
    state = WorkflowState(
        email=make_email(),
        review_decision=ReviewDecision(action="reject", reviewer="r", reason="other"),
    )
    try:
        make_draft_reply_node(None, PROFILE)(state)
    except ValueError:
        return
    raise AssertionError("expected ValueError")
