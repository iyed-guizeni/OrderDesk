CREATE TABLE IF NOT EXISTS review_outcomes (
    email_id     BIGINT       PRIMARY KEY REFERENCES emails (id) ON DELETE CASCADE,
    tenant_id    INT          NOT NULL,
    trace_id     UUID,
    outcome      TEXT         NOT NULL CHECK (outcome IN ('approved_unchanged', 'corrected', 'rejected')),
    reviewer     TEXT         NOT NULL,
    po_number    TEXT,
    lines        JSONB        NOT NULL,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS review_outcomes_tenant_outcome_idx ON review_outcomes (tenant_id, outcome);
