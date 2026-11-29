CREATE TABLE IF NOT EXISTS demo_quotations (
    id           BIGSERIAL    PRIMARY KEY,
    tenant_id    INT          NOT NULL,
    origin       TEXT         NOT NULL,
    customer_id  INT          NOT NULL,
    client_ref   TEXT,
    state        TEXT         NOT NULL DEFAULT 'draft' CHECK (state IN ('draft')),
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, origin)
);

CREATE TABLE IF NOT EXISTS demo_quotation_lines (
    quotation_id  BIGINT   NOT NULL REFERENCES demo_quotations (id) ON DELETE CASCADE,
    position      INT      NOT NULL,
    code          TEXT     NOT NULL,
    quantity      NUMERIC  NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC,
    PRIMARY KEY (quotation_id, position)
);

CREATE TABLE IF NOT EXISTS product_synonyms (
    tenant_id     INT          NOT NULL,
    customer_id   INT          NOT NULL,
    text_norm     TEXT         NOT NULL,
    product_code  TEXT         NOT NULL,
    times_used    INT          NOT NULL DEFAULT 1,
    last_used     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, customer_id, text_norm)
);

CREATE TABLE IF NOT EXISTS product_synonym_events (
    tenant_id     INT          NOT NULL,
    email_id      BIGINT       NOT NULL REFERENCES emails (id) ON DELETE CASCADE,
    customer_id   INT          NOT NULL,
    text_norm     TEXT         NOT NULL,
    product_code  TEXT         NOT NULL,
    outcome       TEXT         NOT NULL CHECK (outcome IN ('learned', 'unchanged', 'forgotten')),
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, email_id, customer_id, text_norm)
);
