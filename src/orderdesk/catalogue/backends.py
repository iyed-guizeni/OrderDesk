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


def open_erp_backend(settings: Settings, conn: psycopg.Connection) -> ErpBackend:
    if settings.erp_backend == "odoo":
        odoo = load_odoo_settings()
        adapter = OdooAdapter(OdooClient(odoo.url, odoo.database, odoo.api_key))
        return ErpBackend("odoo", adapter, adapter)
    erp = PostgresDemoErp(conn, settings.tenant_id)
    if erp.product_count() == 0:
        raise RuntimeError(f"tenant {settings.tenant_id} has no demo products: run scripts/seed_demo_erp.py")
    return ErpBackend("demo", erp, PostgresDrafts(conn, settings.tenant_id))
