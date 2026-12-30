-- The representative support card shown on a linked Trainer's in-game profile.
-- It is a provider-owned entitlement, deliberately separate from gacha copies.

CREATE TABLE displayed_support_cards (
    user_id BIGINT PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    support_id BIGINT NOT NULL,
    limit_break INTEGER NOT NULL CHECK (limit_break BETWEEN 0 AND 4),
    provider_fetched_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_displayed_support_cards_viewer
ON displayed_support_cards(viewer_id);

CREATE INDEX idx_displayed_support_cards_support
ON displayed_support_cards(support_id);
