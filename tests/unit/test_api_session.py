import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from orderdesk.api.app import ApiContext, create_app
from orderdesk.api.schemas import MAX_EMAIL_BODY_CHARS, ApproveIn, LineChangeIn, SendEmailIn, SendReplyIn
from orderdesk.api.session import MAX_TOKEN_CHARS, hash_token, looks_like_token, new_token
from orderdesk.config import Settings
from orderdesk.profiles.packs import get_pack
from tests.fakes import FakeStorage

SETTINGS = Settings(
    database_url="postgresql://unused",
    storage_dir=Path("unused"),
    tenant_id=1,
    erp_backend="demo",
    business_pack="rivalia",
)


def test_tokens_are_random_and_long() -> None:
    first, second = new_token(), new_token()
    assert first != second
    assert len(first) >= 43  # 32 random bytes, base64url


def test_the_hash_is_sha256_hex_and_never_the_token() -> None:
    token = new_token()
    assert hash_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert hash_token(token) != token
    assert len(hash_token(token)) == 64


def test_looks_like_token_refuses_missing_empty_and_oversized_values() -> None:
    assert looks_like_token(new_token())
    assert not looks_like_token(None)
    assert not looks_like_token("")
    assert not looks_like_token("x" * (MAX_TOKEN_CHARS + 1))


def test_send_email_takes_a_sample_or_a_free_text_email() -> None:
    assert SendEmailIn(sample="fr-order").sample == "fr-order"
    free = SendEmailIn(sender="orders@bathhouse-supply.example", subject="Order", body="2 FA21020 please")
    assert free.sample is None


@pytest.mark.parametrize(
    "body",
    [
        {"sample": "fr-order", "body": "and also this"},
        {"sender": "orders@bathhouse-supply.example"},
        {"sender": "orders@bathhouse-supply.example", "body": "   "},
        {"sender": "orders@bathhouse-supply.example", "body": "x" * (MAX_EMAIL_BODY_CHARS + 1)},
        {"sample": "fr-order", "extra": 1},
    ],
)
def test_send_email_refuses_bad_bodies(body: dict) -> None:
    with pytest.raises(ValidationError):
        SendEmailIn.model_validate(body)


@pytest.mark.parametrize(
    "change",
    [
        {"line_index": 0},
        {"line_index": -1, "quantity": 2},
        {"line_index": 0, "quantity": 0},
        {"line_index": 0, "quantity": float("inf")},
        {"line_index": 0, "remove": True, "code": "FA21010"},
    ],
)
def test_line_change_refuses_bad_changes(change: dict) -> None:
    with pytest.raises(ValidationError):
        LineChangeIn.model_validate(change)


def test_a_line_can_be_changed_only_once() -> None:
    with pytest.raises(ValidationError, match="only once"):
        ApproveIn.model_validate(
            {"persona": "lea", "changes": [{"line_index": 0, "quantity": 2}, {"line_index": 0, "remove": True}]}
        )


@pytest.mark.parametrize("persona", [None, "", "root", "Marc"])
def test_a_decision_needs_a_known_persona(persona: str | None) -> None:
    with pytest.raises(ValidationError):
        ApproveIn.model_validate({"persona": persona} if persona is not None else {})


def test_a_line_change_dump_keeps_only_what_was_given() -> None:
    change = LineChangeIn(line_index=1, quantity=4)
    assert change.model_dump(exclude_defaults=True) == {"line_index": 1, "quantity": 4}


def test_reply_text_cannot_be_empty() -> None:
    with pytest.raises(ValidationError):
        SendReplyIn(text="")


def test_the_api_refuses_to_start_on_odoo() -> None:
    context = ApiContext(
        settings=replace(SETTINGS, erp_backend="odoo"),
        pack=get_pack("rivalia"),
        storage=FakeStorage(),
        checkpointer=None,
        open_graph=None,
    )
    with pytest.raises(RuntimeError, match="ERP_BACKEND=demo"):
        create_app(context)
