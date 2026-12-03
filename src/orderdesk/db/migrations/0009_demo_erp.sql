CREATE TABLE IF NOT EXISTS demo_products (
    tenant_id   INT            NOT NULL,
    code        TEXT           NOT NULL,
    code_key    TEXT           NOT NULL,
    name        TEXT           NOT NULL,
    family      TEXT           NOT NULL,
    finish      TEXT,
    uom         TEXT           NOT NULL DEFAULT 'piece',
    active      BOOLEAN        NOT NULL DEFAULT true,
    list_price  NUMERIC(12, 2),
    tokens      TEXT[]         NOT NULL,
    PRIMARY KEY (tenant_id, code_key)
);
CREATE INDEX IF NOT EXISTS demo_products_tokens_idx ON demo_products USING GIN (tokens);

CREATE TABLE IF NOT EXISTS demo_customers (
    tenant_id    INT   NOT NULL,
    customer_id  INT   NOT NULL,
    name         TEXT  NOT NULL,
    email        TEXT  NOT NULL,
    PRIMARY KEY (tenant_id, customer_id),
    UNIQUE (tenant_id, email)
);

CREATE TABLE IF NOT EXISTS demo_orders (
    tenant_id       INT   NOT NULL,
    order_id        TEXT  NOT NULL,
    order_key       TEXT  NOT NULL,
    customer_id     INT   NOT NULL,
    order_date      DATE  NOT NULL,
    client_ref      TEXT,
    client_ref_key  TEXT,
    state           TEXT  NOT NULL CHECK (state IN ('sale', 'cancel')),
    PRIMARY KEY (tenant_id, order_key),
    FOREIGN KEY (tenant_id, customer_id) REFERENCES demo_customers (tenant_id, customer_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS demo_orders_customer_idx ON demo_orders (tenant_id, customer_id, order_date DESC);

CREATE TABLE IF NOT EXISTS demo_order_lines (
    tenant_id  INT            NOT NULL,
    order_key  TEXT           NOT NULL,
    position   INT            NOT NULL,
    code       TEXT           NOT NULL,
    name       TEXT           NOT NULL,
    finish     TEXT,
    quantity   NUMERIC(12, 3) NOT NULL,
    PRIMARY KEY (tenant_id, order_key, position),
    FOREIGN KEY (tenant_id, order_key) REFERENCES demo_orders (tenant_id, order_key) ON DELETE CASCADE
);
