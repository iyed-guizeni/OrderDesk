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
    return Settings(
        database_url=database_url,
        storage_dir=Path(os.environ.get("STORAGE_DIR", "data/storage")),
        tenant_id=int(os.environ.get("TENANT_ID", "1")),
        erp_backend=erp_backend,
        business_pack=business_pack,
    )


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
