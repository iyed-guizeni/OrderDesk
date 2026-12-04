from collections import defaultdict

from pydantic import BaseModel, ConfigDict

from orderdesk.odoo.adapter import SEED_ORIGIN_PREFIX, ilike_exact
from orderdesk.odoo.client import OdooClient
from orderdesk.profiles.demo_catalogue import DEMO_CUSTOMERS, DEMO_PAST_ORDERS, DEMO_PRODUCTS


class OdooSeedCounts(BaseModel):
    model_config = ConfigDict(frozen=True)

    templates: int
    customers: int
    orders: int


def seed_odoo_demo(client: OdooClient) -> OdooSeedCounts:
    templates = 0

    attributes = client.call(
        "product.attribute", "search_read", domain=[["name", "=", "Finish"]], fields=["id", "name"], limit=1
    )
    if attributes:
        finish_id = int(attributes[0]["id"])
    else:
        finish_id = int(
            client.call("product.attribute", "create", vals_list=[{"name": "Finish", "create_variant": "always"}])[0]
        )

    finish_values: dict[str, int] = {}
    finishes = sorted({product.finish for product in DEMO_PRODUCTS if product.finish})
    existing_values = client.call(
        "product.attribute.value",
        "search_read",
        domain=[["attribute_id", "=", finish_id]],
        fields=["id", "name"],
    )
    finish_values.update({str(row["name"]): int(row["id"]) for row in existing_values})
    for finish in finishes:
        if finish not in finish_values:
            finish_values[finish] = int(
                client.call(
                    "product.attribute.value",
                    "create",
                    vals_list=[{"attribute_id": finish_id, "name": finish}],
                )[0]
            )

    grouped: dict[str, list] = defaultdict(list)
    for product in DEMO_PRODUCTS:
        grouped[product.family].append(product)

    for family, products in grouped.items():
        existing_templates = client.call(
            "product.template",
            "search_read",
            domain=[["name", "=", family]],
            fields=["id"],
            limit=1,
        )
        if existing_templates:
            template_id = int(existing_templates[0]["id"])
            variants = client.call(
                "product.product",
                "search_read",
                domain=[["product_tmpl_id", "=", template_id]],
                fields=["id", "product_template_attribute_value_ids", "default_code"],
            )
            if all(product.finish for product in products):
                finish_to_code = {str(product.finish): product.code for product in products}
                ids = [
                    value_id
                    for variant in variants
                    for value_id in (variant.get("product_template_attribute_value_ids") or [])
                ]
                template_values = (
                    client.call(
                        "product.template.attribute.value",
                        "search_read",
                        domain=[["id", "in", ids]],
                        fields=["id", "name"],
                    )
                    if ids
                    else []
                )
                value_id_to_name = {int(row["id"]): str(row.get("name") or "") for row in template_values}
                for variant in variants:
                    ids_for_variant = variant.get("product_template_attribute_value_ids") or []
                    finish_name = next(
                        (value_id_to_name[value_id] for value_id in ids_for_variant if value_id_to_name.get(value_id)),
                        None,
                    )
                    if finish_name in finish_to_code:
                        client.call(
                            "product.product",
                            "write",
                            ids=[int(variant["id"])],
                            vals={"default_code": finish_to_code[finish_name]},
                        )
            elif variants:
                client.call(
                    "product.product", "write", ids=[int(variants[0]["id"])], vals={"default_code": products[0].code}
                )
            if family == "Flexible inox":
                units = client.call("uom.uom", "search_read", domain=[["name", "=", "m"]], fields=["id"], limit=1)
                if units:
                    client.call("product.template", "write", ids=[template_id], vals={"uom_id": int(units[0]["id"])})
            continue

        first_code = products[0].code
        existing = client.call(
            "product.product",
            "search_read",
            domain=[["default_code", "=", first_code]],
            fields=["id"],
            limit=1,
        )
        if existing:
            continue

        vals = {
            "name": family,
            "list_price": products[0].list_price or 0.0,
            "sale_ok": True,
            "type": "consu",
        }
        if family == "Flexible inox":
            units = client.call("uom.uom", "search_read", domain=[["name", "=", "m"]], fields=["id", "name"], limit=1)
            if units:
                vals["uom_id"] = int(units[0]["id"])

        if all(product.finish for product in products):
            value_ids = [finish_values[str(product.finish)] for product in products]
            vals["attribute_line_ids"] = [[0, 0, {"attribute_id": finish_id, "value_ids": [[6, 0, value_ids]]}]]

        template_id = int(client.call("product.template", "create", vals_list=[vals])[0])
        templates += 1

        variants = client.call(
            "product.product",
            "search_read",
            domain=[["product_tmpl_id", "=", template_id]],
            fields=["id", "product_template_attribute_value_ids", "default_code"],
        )
        if all(product.finish for product in products):
            finish_to_code = {str(product.finish): product.code for product in products}
            ids = [
                value_id
                for variant in variants
                for value_id in (variant.get("product_template_attribute_value_ids") or [])
            ]
            template_values = (
                client.call(
                    "product.template.attribute.value",
                    "search_read",
                    domain=[["id", "in", ids]],
                    fields=["id", "name"],
                )
                if ids
                else []
            )
            template_id_to_name = {int(row["id"]): str(row.get("name") or "") for row in template_values}
            for variant in variants:
                ids = variant.get("product_template_attribute_value_ids") or []
                finish_name = next(
                    (template_id_to_name[value_id] for value_id in ids if template_id_to_name.get(value_id)), None
                )
                if finish_name and finish_name in finish_to_code:
                    client.call(
                        "product.product",
                        "write",
                        ids=[int(variant["id"])],
                        vals={"default_code": finish_to_code[finish_name]},
                    )
        else:
            if variants:
                client.call(
                    "product.product", "write", ids=[int(variants[0]["id"])], vals={"default_code": products[0].code}
                )

    customers = 0
    customer_ids: dict[str, int] = {}
    for email, customer in DEMO_CUSTOMERS.items():
        existing = client.call(
            "res.partner",
            "search_read",
            domain=[["email", "=ilike", ilike_exact(email)]],
            fields=["id", "commercial_partner_id"],
            limit=1,
        )
        if existing:
            partner_id = int(existing[0]["id"])
        else:
            partner_id = int(
                client.call(
                    "res.partner",
                    "create",
                    vals_list=[{"name": customer.name, "email": email.lower(), "is_company": True}],
                )[0]
            )
            customers += 1
        customer_ids[customer.name] = partner_id

    orders = 0
    for customer_id, past_orders in DEMO_PAST_ORDERS.items():
        email_match = next((email for email, customer in DEMO_CUSTOMERS.items() if customer.id == customer_id), None)
        if email_match is None:
            continue
        partner_name = DEMO_CUSTOMERS[email_match].name
        partner_id = customer_ids[partner_name]
        for order in past_orders:
            existing = client.call(
                "sale.order",
                "search_read",
                domain=[["origin", "=", f"{SEED_ORIGIN_PREFIX} {order.order_id}"]],
                fields=["id"],
                limit=1,
            )
            if existing:
                continue

            order_lines = []
            for line in order.lines:
                products = client.call(
                    "product.product", "search_read", domain=[["default_code", "=", line.code]], fields=["id"], limit=1
                )
                if not products:
                    continue
                order_lines.append([0, 0, {"product_id": int(products[0]["id"]), "product_uom_qty": line.quantity}])
            order_id = int(
                client.call(
                    "sale.order",
                    "create",
                    vals_list=[
                        {
                            "partner_id": partner_id,
                            "client_order_ref": order.client_ref or False,
                            "origin": f"{SEED_ORIGIN_PREFIX} {order.order_id}",
                            "order_line": order_lines,
                        }
                    ],
                )[0]
            )
            client.call("sale.order", "action_confirm", ids=[order_id])
            client.call("sale.order", "write", ids=[order_id], vals={"date_order": str(order.date)})
            orders += 1

    return OdooSeedCounts(templates=templates, customers=customers, orders=orders)
