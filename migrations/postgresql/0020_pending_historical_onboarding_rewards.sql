-- Preserve historical onboarding monthly rewards for a trainer who has not
-- linked their Discord account yet.  Claiming uses the immutable reward_key,
-- so a later link cannot create a duplicate payout.

CREATE TABLE club_pending_historical_rewards (
    pending_reward_id BIGSERIAL PRIMARY KEY,
    source_club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    reward_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    reward_key TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    reason TEXT NOT NULL,
    reward_data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (source_club_id, viewer_id, reward_key)
);

CREATE INDEX idx_pending_historical_rewards_viewer
ON club_pending_historical_rewards(viewer_id, source_club_id, period_key);
