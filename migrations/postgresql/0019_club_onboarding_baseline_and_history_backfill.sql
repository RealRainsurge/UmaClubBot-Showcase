-- Persist the two onboarding milestones per club.  The first complete roster
-- sync establishes a silent membership baseline, and a new installation can
-- independently finish its one-time historical monthly reward backfill.

CREATE TABLE club_onboarding_state (
    club_id BIGINT PRIMARY KEY REFERENCES clubs(club_id) ON DELETE CASCADE,
    membership_baselined_at TIMESTAMPTZ,
    membership_baseline_member_count INTEGER NOT NULL DEFAULT 0
        CHECK (membership_baseline_member_count >= 0),
    historical_backfill_started_at TIMESTAMPTZ,
    historical_backfill_completed_at TIMESTAMPTZ,
    historical_backfill_last_attempt_at TIMESTAMPTZ
);
