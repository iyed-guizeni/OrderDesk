CREATE TABLE IF NOT EXISTS client_replies (
    email_id    BIGINT       PRIMARY KEY REFERENCES emails (id) ON DELETE CASCADE,
    tenant_id   INT          NOT NULL,
    kind        TEXT         NOT NULL CHECK (kind IN ('confirmation', 'rejection')),
    language    TEXT         NOT NULL CHECK (language IN ('fr', 'en')),
    subject     TEXT         NOT NULL,
    draft_body  TEXT         NOT NULL,
    drafted_by  TEXT         NOT NULL CHECK (drafted_by IN ('llm', 'template')),
    status      TEXT         NOT NULL CHECK (status IN ('waiting', 'deciding', 'sent', 'discarded')),
    final_body  TEXT,
    decided_by  TEXT,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ,
    CHECK ((status = 'sent') = (final_body IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS client_replies_tenant_status_idx ON client_replies (tenant_id, status);

ALTER TABLE review_outcomes ADD COLUMN IF NOT EXISTS reject_reason TEXT
    CHECK (reject_reason IN ('duplicate', 'not_an_order', 'cannot_fulfil', 'other'));
