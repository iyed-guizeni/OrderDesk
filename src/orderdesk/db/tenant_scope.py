"""Scope a connection to one tenant, for Row-Level Security (migration 0015).

After scope_to_tenant(), the connection runs as the restricted role orderdesk_visitor with app.tenant_id set:
Postgres returns, changes and accepts only that tenant's rows, whatever the query says.
Both settings last for the whole session: use it only on a connection that serves this tenant alone and is closed
(or RESET) afterwards, like the API's one-connection-per-request. A future pool must run RESET ALL; RESET ROLE.
"""

import psycopg

VISITOR_ROLE = "orderdesk_visitor"


def scope_to_tenant(conn: psycopg.Connection, tenant_id: int) -> None:
    conn.execute("SELECT set_config('app.tenant_id', %s, false)", (str(tenant_id),))
    conn.execute(f"SET ROLE {VISITOR_ROLE}")
