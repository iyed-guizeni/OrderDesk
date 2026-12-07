-- Daily counters for the public demo's quotas (batch 13): sandboxes per hashed IP, emails per sandbox,
-- LLM calls in total. One row per (day, scope, key); old days are deleted by `scripts/sandbox.py delete-expired`.
CREATE TABLE IF NOT EXISTS usage_counters (
    day    DATE NOT NULL,
    scope  TEXT NOT NULL CHECK (scope IN ('sandboxes_per_ip', 'emails_per_sandbox', 'llm_calls')),
    key    TEXT NOT NULL,
    count  INT  NOT NULL DEFAULT 0,
    PRIMARY KEY (day, scope, key)
);
