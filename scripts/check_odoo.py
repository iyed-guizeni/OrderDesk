"""Check the live Odoo JSON-2 API and required fields."""

import httpx

from orderdesk.config import load_odoo_settings
from orderdesk.odoo.client import OdooClient

FIELDS = {
    "product.product": [
        "default_code",
        "name",
        "product_tmpl_id",
        "product_template_attribute_value_ids",
        "uom_id",
        "active",
        "lst_price",
        "sale_ok",
    ],
    "product.template.attribute.value": ["name"],
    "res.partner": ["email", "commercial_partner_id", "name", "is_company"],
    "sale.order": ["name", "partner_id", "client_order_ref", "origin", "state", "date_order", "order_line"],
    "sale.order.line": ["order_id", "product_id", "product_uom_qty", "price_unit", "display_type", "sequence"],
}


def main() -> None:
    settings = load_odoo_settings()
    try:
        response = httpx.get(f"{settings.url.rstrip('/')}/web/version", timeout=30.0)
        print(response.text)
    except Exception as error:
        print(f"GET /web/version failed: {type(error).__name__}: {error}")

    client = OdooClient(settings.url, settings.database, settings.api_key)
    try:
        for model, fields in FIELDS.items():
            try:
                data = client.call(model, "fields_get", allfields=fields, attributes=["type"])
                for field in fields:
                    if field in data:
                        print(f"ok {model}.{field} ({data[field].get('type', '')})")
                    else:
                        print(f"MISSING {model}.{field}")
            except Exception as error:
                print(f"MISSING {model}: {type(error).__name__}: {error}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
