from collections.abc import Iterable, Mapping

import psycopg
from pydantic import BaseModel, ConfigDict

from orderdesk.catalogue.memory import DRAFT_PREFIX
from orderdesk.catalogue.scoring import product_tokens
from orderdesk.catalogue.text import code_key, tokens
from orderdesk.db.demo_quotations import quotation_row_id
from orderdesk.domain.catalogue import Candidate, Customer, PastOrder, PastOrderLine, Product
from orderdesk.domain.orders import ClientOrder


class SeedCounts(BaseModel):
    model_config = ConfigDict(frozen=True)

    products: int
    customers: int
    orders: int


def seed_catalogue(
    conn: psycopg.Connection,
    tenant_id: int,
    products: Iterable[Product],
    customers: Mapping[str, Customer],
    past_orders: Mapping[int, Iterable[PastOrder]],
) -> SeedCounts:
    """Idempotently seed one tenant's demo catalogue in one transaction."""
    product_list = list(products)
    with conn.transaction():
        for product in product_list:
            conn.execute(
                """
                INSERT INTO demo_products
                    (tenant_id, code, code_key, name, family, finish, uom, active, list_price, tokens)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, code_key) DO UPDATE SET
                    code = EXCLUDED.code, name = EXCLUDED.name, family = EXCLUDED.family,
                    finish = EXCLUDED.finish, uom = EXCLUDED.uom, active = EXCLUDED.active,
                    list_price = EXCLUDED.list_price, tokens = EXCLUDED.tokens
                """,
                (
                    tenant_id,
                    product.code,
                    code_key(product.code),
                    product.name,
                    product.family,
                    product.finish,
                    product.uom,
                    product.active,
                    product.list_price,
                    sorted(product_tokens(product)),
                ),
            )

        for email, customer in customers.items():
            conn.execute(
                """
                INSERT INTO demo_customers (tenant_id, customer_id, name, email)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, customer_id) DO UPDATE SET
                    name = EXCLUDED.name, email = EXCLUDED.email
                """,
                (tenant_id, customer.id, customer.name, email.strip().lower()),
            )

        new_orders = 0
        for customer_id, orders in past_orders.items():
            for order in orders:
                row = conn.execute(
                    """
                    INSERT INTO demo_orders
                        (tenant_id, order_id, order_key, customer_id, order_date, client_ref, client_ref_key, state)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'sale')
                    ON CONFLICT (tenant_id, order_key) DO NOTHING
                    RETURNING order_key
                    """,
                    (
                        tenant_id,
                        order.order_id,
                        code_key(order.order_id),
                        customer_id,
                        order.date,
                        order.client_ref,
                        code_key(order.client_ref) if order.client_ref else None,
                    ),
                ).fetchone()
                if row is None:
                    continue
                new_orders += 1
                for position, line in enumerate(order.lines):
                    conn.execute(
                        """
                        INSERT INTO demo_order_lines
                            (tenant_id, order_key, position, code, name, finish, quantity)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            tenant_id,
                            code_key(order.order_id),
                            position,
                            line.code,
                            line.name,
                            line.finish,
                            line.quantity,
                        ),
                    )

    return SeedCounts(products=len(product_list), customers=len(customers), orders=new_orders)


class PostgresDemoErp:
    """ErpPort + ProductSearch for one tenant on the demo_* tables."""

    def __init__(self, conn: psycopg.Connection, tenant_id: int) -> None:
        self.conn = conn
        self.tenant_id = tenant_id

    def product_count(self) -> int:
        row = self.conn.execute(
            "SELECT count(*) FROM demo_products WHERE tenant_id = %s",
            (self.tenant_id,),
        ).fetchone()
        return row[0]

    def find_customer(self, email: str) -> Customer | None:
        row = self.conn.execute(
            """
            SELECT customer_id, name
            FROM demo_customers
            WHERE tenant_id = %s AND lower(email) = lower(trim(%s))
            """,
            (self.tenant_id, email),
        ).fetchone()
        return None if row is None else Customer(id=row[0], name=row[1])

    def get_product(self, code: str) -> Product | None:
        row = self.conn.execute(
            """
            SELECT code, name, family, finish, uom, active, list_price
            FROM demo_products
            WHERE tenant_id = %s AND code_key = %s
            """,
            (self.tenant_id, code_key(code)),
        ).fetchone()
        return None if row is None else self._product(row)

    def _product(self, row: tuple) -> Product:
        price = None if row[6] is None else float(row[6])
        return Product(
            code=row[0],
            name=row[1],
            family=row[2],
            finish=row[3],
            uom=row[4],
            active=row[5],
            list_price=price,
        )

    def past_orders(self, customer_id: int, limit: int) -> list[PastOrder]:
        rows = self.conn.execute(
            """
            SELECT order_id, order_date, client_ref
            FROM demo_orders
            WHERE tenant_id = %s AND customer_id = %s AND state = 'sale'
            ORDER BY order_date DESC, order_key DESC
            LIMIT %s
            """,
            (self.tenant_id, customer_id, limit),
        ).fetchall()
        return [self._load_past_order(row) for row in rows]

    def _load_past_order(self, row: tuple) -> PastOrder:
        order_id, order_date, client_ref = row
        line_rows = self.conn.execute(
            """
            SELECT code, name, finish, quantity
            FROM demo_order_lines
            WHERE tenant_id = %s AND order_key = %s
            ORDER BY position
            """,
            (self.tenant_id, code_key(order_id)),
        ).fetchall()
        lines = [
            PastOrderLine(code=line[0], name=line[1], finish=line[2], quantity=float(line[3])) for line in line_rows
        ]
        return PastOrder(order_id=order_id, date=order_date, client_ref=client_ref, lines=lines)

    def get_order(self, customer_id: int, order_id: str) -> PastOrder | None:
        row = self.conn.execute(
            """
            SELECT order_id, order_date, client_ref
            FROM demo_orders
            WHERE tenant_id = %s AND customer_id = %s AND state = 'sale' AND order_key = %s
            """,
            (self.tenant_id, customer_id, code_key(order_id)),
        ).fetchone()
        return None if row is None else self._load_past_order(row)

    def find_order_by_client_ref(self, customer_id: int, client_ref: str) -> PastOrder | None:
        row = self.conn.execute(
            """
            SELECT order_id, order_date, client_ref
            FROM demo_orders
            WHERE tenant_id = %s AND customer_id = %s AND state = 'sale' AND client_ref_key = %s
            """,
            (self.tenant_id, customer_id, code_key(client_ref)),
        ).fetchone()
        return None if row is None else self._load_past_order(row)

    def client_orders(self, customer_id: int, limit: int) -> list[ClientOrder]:
        """Confirmed and cancelled orders (demo_orders) and OrderDesk's draft quotations (demo_quotations)."""
        rows = self.conn.execute(
            """
            SELECT kind, ref, state, day, client_ref FROM (
                SELECT 'order' AS kind, order_id AS ref, state, order_date AS day, client_ref,
                       0 AS rank_in_day, 0::bigint AS row_id
                FROM demo_orders
                WHERE tenant_id = %(tenant)s AND customer_id = %(customer)s
                UNION ALL
                SELECT 'quotation', id::text, state, created_at::date, client_ref, 1, id
                FROM demo_quotations
                WHERE tenant_id = %(tenant)s AND customer_id = %(customer)s
            ) AS orders
            ORDER BY day DESC, rank_in_day DESC, row_id DESC, ref DESC
            LIMIT %(limit)s
            """,
            {"tenant": self.tenant_id, "customer": customer_id, "limit": limit},
        ).fetchall()
        return [self._client_order(*row) for row in rows]

    def get_client_order(self, customer_id: int, order_id: str) -> ClientOrder | None:
        row_id = quotation_row_id(order_id)
        if row_id is not None:
            row = self.conn.execute(
                """
                SELECT 'quotation', id::text, state, created_at::date, client_ref FROM demo_quotations
                WHERE tenant_id = %s AND customer_id = %s AND id = %s
                """,
                (self.tenant_id, customer_id, row_id),
            ).fetchone()
        else:
            row = self.conn.execute(
                """
                SELECT 'order', order_id, state, order_date, client_ref FROM demo_orders
                WHERE tenant_id = %s AND customer_id = %s AND order_key = %s
                """,
                (self.tenant_id, customer_id, code_key(order_id)),
            ).fetchone()
        return None if row is None else self._client_order(*row)

    def _client_order(self, kind: str, ref: str, state: str, day, client_ref: str | None) -> ClientOrder:
        if kind == "order":
            past = self._load_past_order((ref, day, client_ref))
            return ClientOrder(
                order_id=past.order_id,
                state="confirmed" if state == "sale" else "cancelled",
                date=day,
                client_ref=client_ref,
                lines=past.lines,
            )
        line_rows = self.conn.execute(
            """
            SELECT l.code, coalesce(p.name, l.code), p.finish, l.quantity
            FROM demo_quotation_lines l
            LEFT JOIN demo_products p
                ON p.tenant_id = %s AND p.code_key = upper(regexp_replace(l.code, '[^[:alnum:]]', '', 'g'))
            WHERE l.quotation_id = %s
            ORDER BY l.position
            """,
            (self.tenant_id, int(ref)),
        ).fetchall()
        return ClientOrder(
            order_id=f"{DRAFT_PREFIX}-{int(ref):04d}",
            state="draft" if state == "draft" else "cancelled",
            date=day,
            client_ref=client_ref,
            lines=[PastOrderLine(code=r[0], name=r[1], finish=r[2], quantity=float(r[3])) for r in line_rows],
        )

    def search(self, text: str, limit: int) -> list[Candidate]:
        wanted = sorted(tokens(text))
        if not wanted:
            return []
        rows = self.conn.execute(
            """
            SELECT code, name, family, finish, uom, active, list_price,
                   cardinality(ARRAY(SELECT unnest(tokens) INTERSECT SELECT unnest(%(wanted)s::text[]))) AS hits
            FROM demo_products
            WHERE tenant_id = %(tenant_id)s AND tokens && %(wanted)s::text[]
            ORDER BY hits DESC, code COLLATE "C"
            LIMIT %(limit)s
            """,
            {"tenant_id": self.tenant_id, "wanted": wanted, "limit": limit},
        ).fetchall()
        return [Candidate(product=self._product(row[:7]), score=round(row[7] / len(wanted), 3)) for row in rows]
