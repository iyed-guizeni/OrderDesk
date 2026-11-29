import psycopg

from orderdesk.catalogue.text import normalize
from orderdesk.domain.quotation import AliasOutcome


class PostgresSynonyms:
    """Product synonyms for one tenant. Implements AliasStore and AliasWriter."""

    def __init__(self, conn: psycopg.Connection, tenant_id: int) -> None:
        self.conn = conn
        self.tenant_id = tenant_id

    def find_alias(self, customer_id: int, text: str) -> str | None:
        text_norm = normalize(text)
        if not text_norm:
            return None
        row = self.conn.execute(
            """
            SELECT product_code
            FROM product_synonyms
            WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s
            """,
            (self.tenant_id, customer_id, text_norm),
        ).fetchone()
        return None if row is None else row[0]

    def learn_alias(self, customer_id: int, text: str, code: str, email_id: int) -> AliasOutcome:
        text_norm = normalize(text)
        if not text_norm:
            raise ValueError("alias text has no normalised words")

        with self.conn.transaction():
            event = self.conn.execute(
                """
                SELECT outcome
                FROM product_synonym_events
                WHERE tenant_id = %s AND email_id = %s AND customer_id = %s AND text_norm = %s
                """,
                (self.tenant_id, email_id, customer_id, text_norm),
            ).fetchone()
            if event is not None:
                return event[0]

            email = self.conn.execute(
                "SELECT 1 FROM emails WHERE id = %s AND tenant_id = %s",
                (email_id, self.tenant_id),
            ).fetchone()
            if email is None:
                raise LookupError(f"email {email_id} not found for tenant {self.tenant_id}")

            row = self.conn.execute(
                """
                SELECT product_code
                FROM product_synonyms
                WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s
                FOR UPDATE
                """,
                (self.tenant_id, customer_id, text_norm),
            ).fetchone()

            if row is None:
                inserted = self.conn.execute(
                    """
                    INSERT INTO product_synonyms (tenant_id, customer_id, text_norm, product_code)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (tenant_id, customer_id, text_norm) DO NOTHING
                    RETURNING product_code
                    """,
                    (self.tenant_id, customer_id, text_norm, code),
                ).fetchone()
                if inserted is not None:
                    outcome: AliasOutcome = "learned"
                else:
                    row = self.conn.execute(
                        """
                        SELECT product_code
                        FROM product_synonyms
                        WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s
                        FOR UPDATE
                        """,
                        (self.tenant_id, customer_id, text_norm),
                    ).fetchone()
                    if row is None:
                        raise RuntimeError("synonym conflict could not be resolved")
                    outcome = self._apply_outcome(customer_id, text_norm, row[0], code)
            else:
                outcome = self._apply_outcome(customer_id, text_norm, row[0], code)

            self.conn.execute(
                """
                INSERT INTO product_synonym_events
                    (tenant_id, email_id, customer_id, text_norm, product_code, outcome)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, email_id, customer_id, text_norm) DO NOTHING
                """,
                (self.tenant_id, email_id, customer_id, text_norm, code, outcome),
            )
            return outcome

    def _apply_outcome(self, customer_id: int, text_norm: str, existing: str, code: str) -> AliasOutcome:
        if existing == code:
            self.conn.execute(
                """
                UPDATE product_synonyms
                SET times_used = times_used + 1, last_used = now()
                WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s
                """,
                (self.tenant_id, customer_id, text_norm),
            )
            return "unchanged"

        self.conn.execute(
            """
            DELETE FROM product_synonyms
            WHERE tenant_id = %s AND customer_id = %s AND text_norm = %s
            """,
            (self.tenant_id, customer_id, text_norm),
        )
        return "forgotten"
