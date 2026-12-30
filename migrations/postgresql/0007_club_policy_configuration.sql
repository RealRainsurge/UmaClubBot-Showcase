-- Club-specific quota, discipline, overtime, and Fans Coverage policy.

BEGIN;

ALTER TABLE guild_installations
ADD COLUMN member_role_id TEXT;

ALTER TABLE guild_installations
ADD COLUMN week5_quota_enabled INTEGER NOT NULL DEFAULT 0
CHECK (week5_quota_enabled IN (0, 1));

ALTER TABLE guild_installations
ADD COLUMN consecutive_strikes_to_flag INTEGER NOT NULL DEFAULT 2
CHECK (consecutive_strikes_to_flag > 0);

ALTER TABLE guild_installations
ADD COLUMN overtime_week1_rank INTEGER
CHECK (overtime_week1_rank IS NULL OR overtime_week1_rank > 0);

ALTER TABLE guild_installations
ADD COLUMN overtime_week2_rank INTEGER
CHECK (overtime_week2_rank IS NULL OR overtime_week2_rank > 0);

ALTER TABLE guild_installations
ADD COLUMN overtime_week3_rank INTEGER
CHECK (overtime_week3_rank IS NULL OR overtime_week3_rank > 0);

ALTER TABLE guild_installations
ADD COLUMN overtime_week4_rank INTEGER
CHECK (overtime_week4_rank IS NULL OR overtime_week4_rank > 0);

ALTER TABLE guild_installations
ADD COLUMN overtime_week5_rank INTEGER
CHECK (overtime_week5_rank IS NULL OR overtime_week5_rank > 0);

ALTER TABLE guild_installations
ADD COLUMN fans_coverage_enabled INTEGER NOT NULL DEFAULT 0
CHECK (fans_coverage_enabled IN (0, 1));

CREATE TABLE club_week_policy_snapshots (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    week_key TEXT NOT NULL,
    base_pass_quota BIGINT NOT NULL CHECK (base_pass_quota > 0),
    base_warning_quota BIGINT NOT NULL CHECK (base_warning_quota >= 0),
    warning_zone_enabled INTEGER NOT NULL DEFAULT 1
        CHECK (warning_zone_enabled IN (0, 1)),
    effective_pass_quota BIGINT NOT NULL CHECK (effective_pass_quota > 0),
    effective_warning_quota BIGINT NOT NULL CHECK (effective_warning_quota >= 0),
    coverage_surcharge BIGINT NOT NULL DEFAULT 0 CHECK (coverage_surcharge >= 0),
    coverage_source_period_key TEXT,
    coverage_source_week_key TEXT,
    consecutive_strikes_to_flag INTEGER NOT NULL
        CHECK (consecutive_strikes_to_flag > 0),
    overtime_rank_threshold INTEGER
        CHECK (overtime_rank_threshold IS NULL OR overtime_rank_threshold > 0),
    calculated_at TIMESTAMPTZ NOT NULL,
    finalized_at TIMESTAMPTZ,
    PRIMARY KEY (club_id, period_key, week_key)
);

CREATE INDEX idx_club_week_policy_finalized
ON club_week_policy_snapshots(club_id, finalized_at, period_key, week_key);

COMMIT;
