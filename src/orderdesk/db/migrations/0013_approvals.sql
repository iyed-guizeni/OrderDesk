-- Batch 12: approval rules and audit log.
-- submitted_by: the person who submitted their changes for approval (four-eyes rule); NULL if nobody did.
ALTER TABLE email_workflows ADD COLUMN IF NOT EXISTS submitted_by TEXT;

-- Who did what at the human gates. Deleted with the email (so with the sandbox).
CREATE TABLE IF NOT EXISTS audit_events (
    id          BIGSERIAL    PRIMARY KEY,
    tenant_id   INT          NOT NULL,
    email_id    BIGINT       NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    actor       TEXT         NOT NULL,
    role        TEXT,
    action      TEXT         NOT NULL CHECK (action IN
                  ('submitted', 'approved', 'rejected', 'refused', 'reply_sent', 'reply_discarded')),
    details     JSONB        NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_tenant_idx ON audit_events (tenant_id, id);
