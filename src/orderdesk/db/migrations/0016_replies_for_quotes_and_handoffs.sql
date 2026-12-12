-- Batch 16: replies to requests for prices (quote) and acknowledgements of emails handed to a colleague.
ALTER TABLE client_replies DROP CONSTRAINT IF EXISTS client_replies_kind_check;
ALTER TABLE client_replies ADD CONSTRAINT client_replies_kind_check
    CHECK (kind IN ('confirmation', 'rejection', 'quote', 'acknowledgement'));

-- The internal note shown with an acknowledgement ({label, team, priority, summary, written_by}). Never sent.
ALTER TABLE client_replies ADD COLUMN IF NOT EXISTS handoff JSONB;
