from dataclasses import dataclass
from typing import Literal

import psycopg

from orderdesk.catalogue.ports import Catalogue, ErpWriter
from orderdesk.config import Settings, load_odoo_settings
from orderdesk.db.demo_erp import PostgresDemoErp
from orderdesk.db.demo_quotations import PostgresDrafts
from orderdesk.odoo.adapter import OdooAdapter
from orderdesk.odoo.client import OdooClient


@dataclass(frozen=True)
class ErpBackend:
    name: Literal["demo", "odoo"]
    catalogue: Catalogue
    writer: ErpWriter

    def close(self) -> None:
        if isinstance(self.catalogue, OdooAdapter):
            self.catalogue.close()


def open_erp_backend(settings: Settings, conn: psycopg.Connection, tenant_id: int | None = None) -> ErpBackend:
    """The ERP for one tenant (default: TENANT_ID). Odoo is one company, so tenant_id only selects demo data."""
    if settings.erp_backend == "odoo":
        odoo = load_odoo_settings()
        adapter = OdooAdapter(OdooClient(odoo.url, odoo.database, odoo.api_key))
        return ErpBackend("odoo", adapter, adapter)
    tenant = settings.tenant_id if tenant_id is None else tenant_id
    erp = PostgresDemoErp(conn, tenant)
    if erp.product_count() == 0:
        raise RuntimeError(f"tenant {tenant} has no demo products: run scripts/seed_demo_erp.py")
    return ErpBackend("demo", erp, PostgresDrafts(conn, tenant))
