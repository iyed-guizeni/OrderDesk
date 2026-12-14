-- Batch 16c: an approved amendment replaces a draft quotation's lines; an approved cancellation cancels it.
ALTER TABLE demo_quotations DROP CONSTRAINT IF EXISTS demo_quotations_state_check;
ALTER TABLE demo_quotations ADD CONSTRAINT demo_quotations_state_check CHECK (state IN ('draft', 'cancel'));
ALTER TABLE demo_quotations ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ;

-- Replies after an approved amendment (amended) or cancellation (cancelled).
ALTER TABLE client_replies DROP CONSTRAINT IF EXISTS client_replies_kind_check;
ALTER TABLE client_replies ADD CONSTRAINT client_replies_kind_check
    CHECK (kind IN ('confirmation', 'rejection', 'quote', 'acknowledgement', 'amended', 'cancelled'));
