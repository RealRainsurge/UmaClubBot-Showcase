-- Allow every equipped trainee to carry two held items.

BEGIN;

ALTER TABLE trainee_held_items
    ADD COLUMN IF NOT EXISTS slot_number INTEGER NOT NULL DEFAULT 1
    CHECK (slot_number BETWEEN 1 AND 2);

ALTER TABLE trainee_held_items
    DROP CONSTRAINT IF EXISTS trainee_held_items_pkey;

ALTER TABLE trainee_held_items
    ADD PRIMARY KEY (user_id, card_id, slot_number);

CREATE INDEX IF NOT EXISTS idx_trainee_held_items_user_card
    ON trainee_held_items(user_id, card_id, slot_number);

COMMIT;
