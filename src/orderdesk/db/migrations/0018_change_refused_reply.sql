-- Batch 16d: the reply to a client whose amendment or cancellation a person rejected (the order stays as it was).
ALTER TABLE client_replies DROP CONSTRAINT IF EXISTS client_replies_kind_check;
ALTER TABLE client_replies ADD CONSTRAINT client_replies_kind_check
    CHECK (kind IN (
        'confirmation', 'rejection', 'quote', 'acknowledgement', 'amended', 'cancelled', 'change_refused'
    ));
