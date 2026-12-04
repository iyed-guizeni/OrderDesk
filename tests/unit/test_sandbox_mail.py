from datetime import UTC, datetime

from orderdesk.intake.parser import parse_email
from orderdesk.profiles.packs import get_pack
from orderdesk.services.sandbox import build_sample_eml


def test_sample_eml_parses_back() -> None:
    pack = get_pack("rivalia")
    sample = next(item for item in pack.samples if item.key == "fr-order")
    raw = build_sample_eml(pack, sample, datetime(2026, 12, 3, 12, 0, tzinfo=UTC))
    parsed = parse_email(raw)
    assert parsed.from_address == sample.sender
    assert parsed.subject == sample.subject
    assert parsed.to_addresses == [pack.mailbox]
    assert "DUR-1203" in parsed.body_text
    assert parsed.message_id.endswith("@orderdesk.synthetic>")
    assert parsed.message_id_is_synthetic is False


def test_each_sample_eml_gets_a_new_message_id() -> None:
    pack = get_pack("rivalia")
    sample = pack.samples[0]
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    first = parse_email(build_sample_eml(pack, sample, now)).message_id
    second = parse_email(build_sample_eml(pack, sample, now)).message_id
    assert first != second
