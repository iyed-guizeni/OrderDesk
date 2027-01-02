-- One row per LLM call (observability B2): names and numbers only, never prompts, answers or error text.
-- Kept 90 days for trends, independent of the 24-hour sandboxes: tenant_id and email_id are plain numbers.
CREATE TABLE IF NOT EXISTS llm_calls (
    id          BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    tenant_id   INT,
    email_id    BIGINT,
    task        TEXT         NOT NULL,
    provider    TEXT,
    model       TEXT,
    ok          BOOLEAN      NOT NULL,
    attempts    INT          NOT NULL,
    fallback    BOOLEAN      NOT NULL,
    ms          INT          NOT NULL,
    tokens_in   INT,
    tokens_out  INT,
    prompt_sha  TEXT
);
CREATE INDEX IF NOT EXISTS llm_calls_created_at ON llm_calls (created_at);

ALTER TABLE llm_calls ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON llm_calls;
CREATE POLICY tenant_isolation ON llm_calls
    USING (tenant_id = app_tenant_id()) WITH CHECK (tenant_id = app_tenant_id());

ALTER TABLE events DROP CONSTRAINT IF EXISTS events_type_check;
ALTER TABLE events ADD CONSTRAINT events_type_check
    CHECK (type IN ('node_started', 'node_finished', 'node_failed', 'tool_call', 'llm_call', 'waiting', 'finished',
                    'failed'));
