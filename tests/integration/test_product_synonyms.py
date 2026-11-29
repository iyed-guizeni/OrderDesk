import psycopg
import pytest

from orderdesk.db.product_synonyms import PostgresSynonyms
from orderdesk.intake.service import ingest_email
from orderdesk.storage import LocalStorage
from tests.integration.helpers import OTHER_TEST_TENANT, TEST_TENANT, fixture_bytes

pytestmark = pytest.mark.integration


def _email(conn: psycopg.Connection, storage: LocalStorage, name: str) -> int:
    result = ingest_email(conn, storage, TEST_TENANT, fixture_bytes(name))
    assert result.email_id is not None
    return result.email_id


def test_learn_unchanged_forgotten_and_rerun(conn: psycopg.Connection, storage: LocalStorage) -> None:
    synonyms = PostgresSynonyms(conn, TEST_TENANT)
    first = _email(conn, storage, "01_karim_order_BM-2291.eml")
    second = _email(conn, storage, "02_garage_dubois_order_no_po.eml")
    third = _email(conn, storage, "03_karim_correction_reply.eml")

    assert synonyms.learn_alias(51, "Colonne Thermostatique", "PH60251", first) == "learned"
    assert synonyms.find_alias(51, "colonne thermostatique") == "PH60251"
    assert synonyms.learn_alias(51, "colonne thermostatique", "PH60251", second) == "unchanged"
    row = conn.execute(
        "SELECT times_used FROM product_synonyms WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s",
        (TEST_TENANT, 51, "colonne thermostatique"),
    ).fetchone()
    assert row == (2,)

    assert synonyms.learn_alias(51, "Colonne Thermostatique", "PH60252", third) == "forgotten"
    assert synonyms.find_alias(51, "colonne thermostatique") is None
    assert synonyms.learn_alias(51, "Colonne Thermostatique", "PH60252", third) == "forgotten"
    assert synonyms.find_alias(51, "colonne thermostatique") is None


def test_learn_rerun_after_learned_changes_nothing(conn: psycopg.Connection, storage: LocalStorage) -> None:
    synonyms = PostgresSynonyms(conn, TEST_TENANT)
    email_id = _email(conn, storage, "04_karim_order_duplicate.eml")

    assert synonyms.learn_alias(52, "mitigeur noir", "PF60376", email_id) == "learned"
    assert synonyms.learn_alias(52, "mitigeur noir", "PF60376", email_id) == "learned"
    row = conn.execute(
        "SELECT times_used FROM product_synonyms WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s",
        (TEST_TENANT, 52, "mitigeur noir"),
    ).fetchone()
    assert row == (1,)


def test_other_tenant_cannot_see_or_learn_test_email(conn: psycopg.Connection, storage: LocalStorage) -> None:
    email_id = _email(conn, storage, "01_karim_order_BM-2291.eml")
    PostgresSynonyms(conn, TEST_TENANT).learn_alias(51, "colonne noire", "PH60251", email_id)

    other = PostgresSynonyms(conn, OTHER_TEST_TENANT)
    assert other.find_alias(51, "colonne noire") is None
    with pytest.raises(LookupError):
        other.learn_alias(51, "colonne noire", "PH60251", email_id)


def test_empty_text_is_rejected(conn: psycopg.Connection) -> None:
    synonyms = PostgresSynonyms(conn, TEST_TENANT)
    assert synonyms.find_alias(51, "  ") is None
    with pytest.raises(ValueError):
        synonyms.learn_alias(51, "  ", "PH60251", 999)
