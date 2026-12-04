"""Seed the Postgres demo ERP catalogue for the configured tenant."""

from orderdesk.config import load_settings
from orderdesk.db.connection import connect
from orderdesk.db.demo_erp import seed_catalogue
from orderdesk.profiles.packs import get_pack


def main() -> None:
    settings = load_settings()
    pack = get_pack(settings.business_pack)
    with connect(settings.database_url) as conn:
        counts = seed_catalogue(
            conn,
            settings.tenant_id,
            pack.products,
            pack.customers,
            pack.past_orders,
        )
    print(
        f"seeded tenant {settings.tenant_id} with pack {pack.name}: {counts.products} products, "
        f"{counts.customers} customers, {counts.orders} new orders"
    )


if __name__ == "__main__":
    main()
