"""Seed the Odoo 19 demo catalogue."""

from orderdesk.config import load_odoo_settings
from orderdesk.odoo.client import OdooClient
from orderdesk.odoo.seed import seed_odoo_demo


def main() -> None:
    settings = load_odoo_settings()
    client = OdooClient(settings.url, settings.database, settings.api_key)
    try:
        counts = seed_odoo_demo(client)
        print(f"created {counts.templates} templates")
        print(f"created {counts.customers} customers")
        print(f"created {counts.orders} orders")
        print(f"created: {counts.templates} templates, {counts.customers} customers, {counts.orders} orders")
    finally:
        client.close()


if __name__ == "__main__":
    main()
