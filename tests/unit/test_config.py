import pytest

from orderdesk.config import load_odoo_settings, load_settings


def test_erp_backend_defaults_to_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.delenv("ERP_BACKEND", raising=False)
    assert load_settings().erp_backend == "demo"


def test_erp_backend_rejects_other_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.setenv("ERP_BACKEND", "other")
    with pytest.raises(RuntimeError, match="ERP_BACKEND must be demo or odoo"):
        load_settings()


def test_business_pack_defaults_to_rivalia(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.delenv("BUSINESS_PACK", raising=False)
    monkeypatch.setattr("orderdesk.config.load_dotenv", lambda: None)
    assert load_settings().business_pack == "rivalia"


def test_business_pack_rejects_other_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.setenv("BUSINESS_PACK", "other")
    monkeypatch.setattr("orderdesk.config.load_dotenv", lambda: None)
    with pytest.raises(RuntimeError, match="BUSINESS_PACK must be rivalia or ondyna"):
        load_settings()


@pytest.mark.parametrize("given", ["TURNSTILE_SECRET_KEY", "TURNSTILE_SITE_KEY"])
def test_turnstile_needs_both_keys(monkeypatch: pytest.MonkeyPatch, given: str) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.delenv("TURNSTILE_SECRET_KEY", raising=False)
    monkeypatch.delenv("TURNSTILE_SITE_KEY", raising=False)
    monkeypatch.setenv(given, "x")
    monkeypatch.setattr("orderdesk.config.load_dotenv", lambda: None)
    with pytest.raises(RuntimeError, match="TURNSTILE_SITE_KEY"):
        load_settings()


def test_turnstile_keys_together_turn_the_captcha_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_DATABASE_URL", "postgresql://example")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "site")
    monkeypatch.setattr("orderdesk.config.load_dotenv", lambda: None)
    settings = load_settings()
    assert (settings.turnstile_secret, settings.turnstile_site_key) == ("secret", "site")


def test_odoo_settings_name_the_missing_variable_without_its_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ODOO_DB", raising=False)
    monkeypatch.delenv("ODOO_API_KEY", raising=False)
    monkeypatch.setattr("orderdesk.config.load_dotenv", lambda: None)
    with pytest.raises(RuntimeError, match="ODOO_DB"):
        load_odoo_settings()
