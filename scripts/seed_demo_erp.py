"""Seed the Postgres demo ERP catalogue for the configured tenant."""

from orderdesk.config import load_settings
from orderdesk.db.connection import connect
from orderdesk.db.demo_erp import seed_catalogue
from orderdesk.profiles.demo_catalogue import DEMO_CUSTOMERS, DEMO_PAST_ORDERS, DEMO_PRODUCTS


def main() -> None:
    settings = load_settings()
    with connect(settings.database_url) as conn:
        counts = seed_catalogue(
            conn,
            settings.tenant_id,
            DEMO_PRODUCTS,
            DEMO_CUSTOMERS,
            DEMO_PAST_ORDERS,
        )
    print(
        f"seeded tenant {settings.tenant_id}: {counts.products} products, "
        f"{counts.customers} customers, {counts.orders} new orders"
    )


if __name__ == "__main__":
    main()
