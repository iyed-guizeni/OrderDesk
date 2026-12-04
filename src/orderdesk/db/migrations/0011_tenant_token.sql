-- Anonymous sandboxes (ADR 36): the browser holds a secret token in a cookie; we store only its sha256 hash.
ALTER TABLE tenants ADD COLUMN IF NOT EXISTS token_hash TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS tenants_token_hash_idx ON tenants (token_hash) WHERE token_hash IS NOT NULL;
