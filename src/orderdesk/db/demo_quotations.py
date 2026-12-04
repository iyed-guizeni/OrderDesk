import re

import psycopg

from orderdesk.catalogue.memory import DRAFT_PREFIX
from orderdesk.domain.quotation import ORIGIN_PREFIX, QuotationLine, QuotationRequest


class PostgresDrafts:
    """The write side of the demo ERP for one tenant. Implements ErpWriter."""

    def __init__(self, conn: psycopg.Connection, tenant_id: int) -> None:
        self.conn = conn
        self.tenant_id = tenant_id

    def create_draft_quotation(self, request: QuotationRequest) -> str:
        if not request.origin.startswith(f"{ORIGIN_PREFIX} {self.tenant_id}-"):
            raise ValueError("quotation origin belongs to another tenant")

        with self.conn.transaction():
            row = self.conn.execute(
                """
                INSERT INTO demo_quotations (tenant_id, origin, customer_id, client_ref)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, origin) DO NOTHING
                RETURNING id
                """,
                (self.tenant_id, request.origin, request.customer_id, request.client_ref),
            ).fetchone()
            if row is None:
                row = self.conn.execute(
                    "SELECT id FROM demo_quotations WHERE tenant_id = %s AND origin = %s",
                    (self.tenant_id, request.origin),
                ).fetchone()
            else:
                quotation_id = int(row[0])
                for position, line in enumerate(request.lines):
                    self.conn.execute(
                        """
                        INSERT INTO demo_quotation_lines (quotation_id, position, code, quantity, unit_price)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (quotation_id, position, line.code, line.quantity, line.unit_price),
                    )

        return f"{DRAFT_PREFIX}-{int(row[0]):04d}"

    def get_quotation(self, quotation_id: str) -> tuple[QuotationRequest, str] | None:
        match = re.fullmatch(rf"{DRAFT_PREFIX}-(\d+)", quotation_id)
        if match is None:
            return None
        row = self.conn.execute(
            """
            SELECT origin, customer_id, client_ref, state
            FROM demo_quotations
            WHERE tenant_id = %s AND id = %s
            """,
            (self.tenant_id, int(match.group(1))),
        ).fetchone()
        if row is None:
            return None

        rows = self.conn.execute(
            """
            SELECT code, quantity, unit_price
            FROM demo_quotation_lines
            WHERE quotation_id = %s
            ORDER BY position
            """,
            (int(match.group(1)),),
        ).fetchall()
        lines = [
            QuotationLine(code=code, quantity=float(quantity), unit_price=None if price is None else float(price))
            for code, quantity, price in rows
        ]
        request = QuotationRequest(origin=row[0], customer_id=row[1], client_ref=row[2], lines=lines)
        return request, row[3]

    def list_quotations(self, limit: int) -> list[tuple[str, QuotationRequest, str]]:
        """The tenant's newest draft quotations: (quotation id, request, state)."""
        rows = self.conn.execute(
            """
            SELECT id FROM demo_quotations
            WHERE tenant_id = %s
            ORDER BY created_at DESC, id DESC
            LIMIT %s
            """,
            (self.tenant_id, limit),
        ).fetchall()
        result: list[tuple[str, QuotationRequest, str]] = []
        for (row_id,) in rows:
            quotation_id = f"{DRAFT_PREFIX}-{int(row_id):04d}"
            stored = self.get_quotation(quotation_id)
            if stored is not None:
                result.append((quotation_id, *stored))
        return result
