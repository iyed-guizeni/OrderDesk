import re
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from orderdesk.catalogue.memory import DRAFT_PREFIX
from orderdesk.catalogue.ports import NotADraft
from orderdesk.domain.quotation import ORIGIN_PREFIX, QuotationLine, QuotationRequest


def quotation_row_id(quotation_id: str) -> int | None:
    """'DRAFT-0003' -> 3; anything else (a confirmed order id, a typo) -> None."""
    match = re.fullmatch(rf"{DRAFT_PREFIX}-(\d+)", quotation_id.strip(), flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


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

    @contextmanager
    def customer_lock(self, customer_id: int) -> Iterator[None]:
        """One transaction holding a lock on (tenant, customer) until it commits: a second approval for the same
        client waits here, then sees the first one's quotation. The writes inside become savepoints of it."""
        with self.conn.transaction():
            self.conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"orderdesk:quotation:{self.tenant_id}:{customer_id}",),
            )
            yield

    def quotation_for_origin(self, origin: str) -> str | None:
        row = self.conn.execute(
            "SELECT id FROM demo_quotations WHERE tenant_id = %s AND origin = %s", (self.tenant_id, origin)
        ).fetchone()
        return None if row is None else f"{DRAFT_PREFIX}-{int(row[0]):04d}"

    def _lock_own(self, quotation_id: str, customer_id: int) -> tuple[int, str]:
        """Lock this customer's quotation row (call inside a transaction): (row id, state), or NotADraft."""
        row_id = quotation_row_id(quotation_id)
        row = None
        if row_id is not None:
            row = self.conn.execute(
                "SELECT state FROM demo_quotations WHERE tenant_id = %s AND id = %s AND customer_id = %s FOR UPDATE",
                (self.tenant_id, row_id, customer_id),
            ).fetchone()
        if row_id is None or row is None:
            raise NotADraft(f"{quotation_id} is not a draft quotation of customer {customer_id}")
        return row_id, row[0]

    def update_draft_quotation(self, quotation_id: str, customer_id: int, lines: list[QuotationLine]) -> None:
        if not lines:
            raise ValueError("an amended quotation needs at least one line")
        with self.conn.transaction():
            row_id, state = self._lock_own(quotation_id, customer_id)
            if state != "draft":
                raise NotADraft(f"{quotation_id} is {state}, not a draft")
            self.conn.execute("DELETE FROM demo_quotation_lines WHERE quotation_id = %s", (row_id,))
            for position, line in enumerate(lines):
                self.conn.execute(
                    """
                    INSERT INTO demo_quotation_lines (quotation_id, position, code, quantity, unit_price)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (row_id, position, line.code, line.quantity, line.unit_price),
                )
            self.conn.execute("UPDATE demo_quotations SET updated_at = now() WHERE id = %s", (row_id,))

    def cancel_draft_quotation(self, quotation_id: str, customer_id: int) -> None:
        with self.conn.transaction():
            row_id, state = self._lock_own(quotation_id, customer_id)
            if state == "draft":
                self.conn.execute(
                    "UPDATE demo_quotations SET state = 'cancel', updated_at = now() WHERE id = %s", (row_id,)
                )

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
