"""Integration tests for the migration runner."""

import psycopg
import pytest

from orderdesk.db.migrate import apply_migrations, pending_migrations

pytestmark = pytest.mark.integration


def test_all_migrations_are_applied_and_running_again_does_nothing(conn: psycopg.Connection) -> None:
    apply_migrations(conn)

    assert pending_migrations(conn) == []
    assert apply_migrations(conn) == []

    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
    assert versions[:19] == [
        "0001_init",
        "0002_jobs",
        "0003_jobs_fairness",
        "0004_jobs_claimed_at",
        "0005_email_workflows",
        "0006_demo_quotations_and_synonyms",
        "0007_review_outcomes",
        "0008_client_replies",
        "0009_demo_erp",
        "0010_tenants",
        "0011_tenant_token",
        "0012_events",
        "0013_approvals",
        "0014_usage_counters",
        "0015_row_level_security",
        "0016_replies_for_quotes_and_handoffs",
        "0017_amend_and_cancel_drafts",
        "0018_change_refused_reply",
        "0019_revoke_supabase_api_roles",
    ]
