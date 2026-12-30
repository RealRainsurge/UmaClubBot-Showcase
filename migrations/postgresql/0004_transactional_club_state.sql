BEGIN;

CREATE TABLE club_member_state (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    trainer_name TEXT NOT NULL,
    membership_status TEXT NOT NULL DEFAULT 'active',
    payload_json JSONB NOT NULL,
    source_updated_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);
CREATE INDEX idx_club_member_state_name
ON club_member_state(club_id, lower(trainer_name));
CREATE INDEX idx_club_member_state_status
ON club_member_state(club_id, membership_status);

CREATE TABLE club_weekly_state (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    week_key TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    source_snapshot_id BIGINT REFERENCES club_snapshots(snapshot_id),
    finalized_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, period_key, week_key)
);

CREATE TABLE club_strike_state (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);

CREATE TABLE club_monthly_award_state (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    counters_applied_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, period_key)
);

CREATE TABLE club_monthly_discipline_state (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    strike_count INTEGER NOT NULL DEFAULT 0 CHECK (strike_count >= 0),
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, period_key)
);

CREATE TABLE club_rank_history (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    rank INTEGER,
    source_snapshot_id BIGINT REFERENCES club_snapshots(snapshot_id),
    recorded_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, period_key)
);

CREATE TABLE club_future_excuses (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    starts_on DATE NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);

CREATE TABLE club_report_delivery_claims (
    club_id BIGINT NOT NULL,
    report_key TEXT NOT NULL,
    claim_token TEXT NOT NULL,
    claimed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, report_key),
    FOREIGN KEY (club_id, report_key)
        REFERENCES club_reports(club_id, report_key) ON DELETE CASCADE
);

CREATE TABLE club_membership_event_deliveries (
    membership_event_id BIGINT PRIMARY KEY
        REFERENCES club_membership_events(membership_event_id) ON DELETE CASCADE,
    claim_token TEXT,
    claimed_at TIMESTAMPTZ,
    delivered_at TIMESTAMPTZ,
    channel_id TEXT,
    message_id TEXT
);

CREATE TABLE club_legacy_imports (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    source_digest TEXT NOT NULL,
    summary_json JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, source_name)
);

CREATE TABLE club_processed_reward_reports (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    report_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    processed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, report_key)
);

DO $$
BEGIN
    IF to_regclass('public.processed_reward_reports') IS NOT NULL THEN
        INSERT INTO club_processed_reward_reports (
            club_id, report_key, report_type, processed_at
        )
        SELECT 1, report_key, report_type, processed_at
        FROM processed_reward_reports
        ON CONFLICT (club_id, report_key) DO NOTHING;
    END IF;
END
$$;

ALTER TABLE outing_fan_exchange
ADD COLUMN IF NOT EXISTS source_club_id BIGINT NOT NULL DEFAULT 1
    REFERENCES clubs(club_id);

COMMIT;
