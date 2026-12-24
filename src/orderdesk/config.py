import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    database_url: str
    storage_dir: Path
    tenant_id: int
    erp_backend: Literal["demo", "odoo"]
    business_pack: Literal["rivalia", "ondyna"]
    # public demo protection (batch 13); the defaults suit local development
    llm_calls_per_day: int = 300  # all sandboxes together: about 50-100 demo runs
    emails_per_sandbox_per_day: int = 20
    sandboxes_per_ip_per_day: int = 3
    turnstile_secret: str | None = None  # None: captcha off (local dev only; production must set it)
    turnstile_site_key: str | None = None  # public: the page needs it to show the widget
    ip_hash_secret: str | None = None  # None: a random one per process (counts reset on restart)
    # product page (public, shown to every visitor). None: that link or line is not shown.
    contact_linkedin_url: str | None = None  # the "Adapt it to your business" button
    source_code_url: str | None = None  # "For engineers: the code" link
    publisher_name: str | None = None  # legal notice: who publishes the site
    hosting_provider: str | None = None  # legal notice: who hosts it


def load_settings() -> Settings:
    load_dotenv()
    database_url = os.environ.get("APP_DATABASE_URL")
    if not database_url:
        raise RuntimeError("APP_DATABASE_URL is missing. Add it to your .env file.")
    erp_backend = os.environ.get("ERP_BACKEND", "demo")
    if erp_backend not in {"demo", "odoo"}:
        raise RuntimeError("ERP_BACKEND must be demo or odoo")
    business_pack = os.environ.get("BUSINESS_PACK", "rivalia")
    if business_pack not in {"rivalia", "ondyna"}:
        raise RuntimeError("BUSINESS_PACK must be rivalia or ondyna")
    turnstile_secret = os.environ.get("TURNSTILE_SECRET_KEY") or None
    turnstile_site_key = os.environ.get("TURNSTILE_SITE_KEY") or None
    if (turnstile_secret is None) != (turnstile_site_key is None):
        raise RuntimeError("set both TURNSTILE_SECRET_KEY and TURNSTILE_SITE_KEY, or neither (captcha off)")
    return Settings(
        database_url=database_url,
        storage_dir=Path(os.environ.get("STORAGE_DIR", "data/storage")),
        tenant_id=int(os.environ.get("TENANT_ID", "1")),
        erp_backend=erp_backend,
        business_pack=business_pack,
        llm_calls_per_day=_int_env("LLM_CALLS_PER_DAY", 300),
        emails_per_sandbox_per_day=_int_env("EMAILS_PER_SANDBOX_PER_DAY", 20),
        sandboxes_per_ip_per_day=_int_env("SANDBOXES_PER_IP_PER_DAY", 3),
        turnstile_secret=turnstile_secret,
        turnstile_site_key=turnstile_site_key,
        ip_hash_secret=os.environ.get("IP_HASH_SECRET") or None,
        contact_linkedin_url=_https_url_env("CONTACT_LINKEDIN_URL"),
        source_code_url=_https_url_env("SOURCE_CODE_URL"),
        publisher_name=os.environ.get("PUBLISHER_NAME", "").strip() or None,
        hosting_provider=os.environ.get("HOSTING_PROVIDER", "").strip() or None,
    )


def _https_url_env(name: str) -> str | None:
    """An optional link shown on the public page: https only, so a wrong value can never become javascript: or http:."""
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    if not value.startswith("https://") or any(char.isspace() for char in value):
        raise RuntimeError(f"{name} must be an https:// URL")
    return value


def _int_env(name: str, default: int) -> int:
    value = os.environ.get(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number") from None


@dataclass(frozen=True)
class OdooSettings:
    url: str
    database: str
    api_key: str


def load_odoo_settings() -> OdooSettings:
    load_dotenv()
    database = os.environ.get("ODOO_DB")
    if not database:
        raise RuntimeError("ODOO_DB is missing")
    api_key = os.environ.get("ODOO_API_KEY")
    if not api_key:
        raise RuntimeError("ODOO_API_KEY is missing")
    return OdooSettings(
        url=os.environ.get("ODOO_URL", "http://localhost:8069"),
        database=database,
        api_key=api_key,
    )
