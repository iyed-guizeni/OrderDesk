-- Live workflow events for the demo (batch 11): the worker and the review/reply actions write them,
-- the API pushes them to the browser over SSE. seq is gap-free per tenant, in commit order (see db/events.py),
-- so a reconnecting browser can ask for "everything after seq N" without missing or repeating one.
CREATE TABLE IF NOT EXISTS events (
    tenant_id   INT          NOT NULL,
    seq         BIGINT       NOT NULL,
    email_id    BIGINT       NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    type        TEXT         NOT NULL CHECK (type IN
                  ('node_started', 'node_finished', 'node_failed', 'tool_call', 'waiting', 'finished', 'failed')),
    node        TEXT,
    facts       JSONB        NOT NULL DEFAULT '{}',
    ms          INT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, seq)
);
