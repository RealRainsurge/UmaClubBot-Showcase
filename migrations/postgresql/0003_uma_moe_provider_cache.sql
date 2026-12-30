BEGIN;

CREATE TABLE uma_moe_circle_cache (
    circle_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    club_id BIGINT REFERENCES clubs(club_id) ON DELETE CASCADE,
    payload_json JSONB NOT NULL,
    provider_last_updated_at TIMESTAMPTZ,
    provider_last_live_update_at TIMESTAMPTZ,
    fetched_at TIMESTAMPTZ NOT NULL,
    live_data_age_seconds DOUBLE PRECISION,
    roster_data_age_seconds DOUBLE PRECISION,
    response_status INTEGER NOT NULL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0),
    next_eligible_refresh_at TIMESTAMPTZ NOT NULL,
    last_error_kind TEXT,
    last_error TEXT,
    finalized_at TIMESTAMPTZ,
    PRIMARY KEY (circle_id, period_key)
);

CREATE INDEX idx_uma_moe_cache_club_period
ON uma_moe_circle_cache(club_id, period_key);

CREATE INDEX idx_uma_moe_cache_refresh
ON uma_moe_circle_cache(next_eligible_refresh_at)
WHERE finalized_at IS NULL;

CREATE TABLE uma_moe_refresh_backoff (
    circle_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    club_id BIGINT REFERENCES clubs(club_id) ON DELETE CASCADE,
    response_status INTEGER,
    consecutive_failures INTEGER NOT NULL DEFAULT 1
        CHECK (consecutive_failures >= 1),
    next_eligible_refresh_at TIMESTAMPTZ NOT NULL,
    last_error_kind TEXT NOT NULL,
    last_error TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (circle_id, period_key)
);

CREATE INDEX idx_uma_moe_backoff_refresh
ON uma_moe_refresh_backoff(next_eligible_refresh_at);

CREATE TABLE uma_moe_request_events (
    request_event_id BIGSERIAL PRIMARY KEY,
    circle_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ NOT NULL,
    status_code INTEGER,
    outcome TEXT NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    latency_ms DOUBLE PRECISION NOT NULL CHECK (latency_ms >= 0)
);

CREATE INDEX idx_uma_moe_requests_time
ON uma_moe_request_events(requested_at);

CREATE INDEX idx_uma_moe_requests_circle_time
ON uma_moe_request_events(circle_id, requested_at);

ALTER TABLE club_sync_state
ADD COLUMN last_response_status INTEGER;

ALTER TABLE club_sync_state
ADD COLUMN next_eligible_refresh_at TIMESTAMPTZ;

ALTER TABLE club_sync_state
ADD COLUMN last_cache_age_seconds DOUBLE PRECISION;

COMMIT;
