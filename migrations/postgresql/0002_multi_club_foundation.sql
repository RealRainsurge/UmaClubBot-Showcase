-- Phase 1 production schema contract for PostgreSQL 16+.
-- The global player/economy schema is ported before this migration is applied.
-- All external Discord and uma.moe identifiers are stored losslessly as text.

BEGIN;

CREATE TABLE clubs (
    club_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    circle_id TEXT UNIQUE,
    club_name TEXT NOT NULL,
    leader_viewer_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('migration_pending', 'pending', 'active', 'suspended',
                   'ownership_review', 'deletion_requested', 'deleted')
    ),
    timezone_name TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at TIMESTAMPTZ,
    suspended_at TIMESTAMPTZ,
    deletion_requested_at TIMESTAMPTZ
);

CREATE TABLE guild_installations (
    installation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL UNIQUE REFERENCES clubs(club_id) ON DELETE CASCADE,
    guild_id TEXT NOT NULL UNIQUE,
    verified_owner_discord_id TEXT,
    officer_role_id TEXT,
    bot_channel_id TEXT,
    weekly_channel_id TEXT,
    monthly_channel_id TEXT,
    member_status_channel_id TEXT,
    ura_league_channel_id TEXT,
    pass_quota BIGINT NOT NULL DEFAULT 21000000 CHECK (pass_quota > 0),
    warning_quota BIGINT NOT NULL DEFAULT 18000000 CHECK (warning_quota >= 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'active', 'suspended', 'ownership_review',
                   'deletion_requested', 'deleted')
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at TIMESTAMPTZ,
    CHECK (warning_quota < pass_quota)
);

CREATE TABLE trainer_links (
    link_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    unlinked_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX one_active_link_per_user
ON trainer_links(user_id) WHERE unlinked_at IS NULL;
CREATE UNIQUE INDEX one_active_link_per_viewer
ON trainer_links(viewer_id) WHERE unlinked_at IS NULL;

CREATE TABLE club_memberships (
    membership_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    trainer_name TEXT NOT NULL,
    joined_at TIMESTAMPTZ NOT NULL,
    left_at TIMESTAMPTZ,
    last_synced_at TIMESTAMPTZ,
    UNIQUE (club_id, viewer_id, joined_at)
);
CREATE UNIQUE INDEX one_active_club_per_viewer
ON club_memberships(viewer_id) WHERE left_at IS NULL;
CREATE INDEX active_members_by_club
ON club_memberships(club_id, trainer_name) WHERE left_at IS NULL;

CREATE TABLE club_membership_events (
    membership_event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('joined', 'left', 'rejoined')),
    trainer_name TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_snapshot_id BIGINT
);

CREATE TABLE club_snapshots (
    snapshot_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    snapshot_type TEXT NOT NULL CHECK (
        snapshot_type IN ('current', 'historical_final', 'manual_repair')
    ),
    source_updated_at TIMESTAMPTZ,
    payload_json JSONB NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finalized_at TIMESTAMPTZ,
    UNIQUE (club_id, period_key, snapshot_type)
);

CREATE TABLE club_sync_state (
    club_id BIGINT PRIMARY KEY REFERENCES clubs(club_id) ON DELETE CASCADE,
    last_attempted_at TIMESTAMPTZ,
    last_succeeded_at TIMESTAMPTZ,
    last_source_updated_at TIMESTAMPTZ,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    current_period_key TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE club_reports (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    report_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    content_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    posted_at TIMESTAMPTZ,
    channel_id TEXT,
    message_id TEXT,
    PRIMARY KEY (club_id, report_key)
);

CREATE TABLE club_discipline_records (
    discipline_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    record_type TEXT NOT NULL CHECK (
        record_type IN ('warning', 'strike', 'removal_review', 'excuse', 'note')
    ),
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'resolved', 'revoked')
    ),
    reason TEXT,
    created_by_discord_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);
CREATE INDEX club_discipline_period
ON club_discipline_records(club_id, period_key, record_type, status);

CREATE TABLE club_ownership_verifications (
    verification_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    requested_by_discord_id TEXT NOT NULL,
    expected_leader_viewer_id TEXT NOT NULL,
    verification_phrase TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'verified', 'expired', 'rejected')
    ),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at TIMESTAMPTZ,
    expires_at TIMESTAMPTZ
);

CREATE TABLE club_audit_log (
    audit_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT REFERENCES clubs(club_id) ON DELETE SET NULL,
    installation_id BIGINT REFERENCES guild_installations(installation_id)
        ON DELETE SET NULL,
    actor_discord_id TEXT,
    event_type TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    details_json JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX club_audit_time ON club_audit_log(club_id, created_at DESC);

CREATE TABLE club_reward_entitlements (
    entitlement_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    source_club_id BIGINT NOT NULL REFERENCES clubs(club_id),
    reward_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    reward_key TEXT NOT NULL,
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, reward_type, period_key, reward_key)
);

ALTER TABLE challenges
ADD COLUMN club_id BIGINT NOT NULL REFERENCES clubs(club_id);
ALTER TABLE races
ADD COLUMN club_id BIGINT NOT NULL REFERENCES clubs(club_id);
CREATE INDEX challenges_club_status
ON challenges(club_id, status, created_at);
CREATE INDEX races_club_status
ON races(club_id, status, started_at);

ALTER TABLE carat_transactions
ADD COLUMN source_club_id BIGINT REFERENCES clubs(club_id),
ADD COLUMN source_period_key TEXT;
ALTER TABLE reward_history
ADD COLUMN source_club_id BIGINT REFERENCES clubs(club_id),
ADD COLUMN source_period_key TEXT;
ALTER TABLE daily_claims
ADD COLUMN source_club_id BIGINT REFERENCES clubs(club_id),
ADD COLUMN source_period_key TEXT;

CREATE TABLE ura_seasons (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    month_key TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'regular_season',
    started_at TIMESTAMPTZ NOT NULL,
    suspended_at TIMESTAMPTZ,
    regular_finalized_at TIMESTAMPTZ,
    tournament_created_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    champion_id BIGINT REFERENCES players(user_id),
    tournament_cancelled INTEGER NOT NULL DEFAULT 0
        CHECK (tournament_cancelled IN (0, 1)),
    PRIMARY KEY (club_id, month_key)
);

CREATE TABLE ura_participants (
    club_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    user_id BIGINT NOT NULL REFERENCES players(user_id),
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    distance_total DOUBLE PRECISION NOT NULL DEFAULT 0,
    turn_total INTEGER NOT NULL DEFAULT 0,
    current_streak INTEGER NOT NULL DEFAULT 0,
    seed INTEGER,
    joined_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, month_key, user_id),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_series (
    series_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    round_key TEXT NOT NULL,
    bracket_slot INTEGER NOT NULL,
    player_one_id BIGINT NOT NULL REFERENCES players(user_id),
    player_two_id BIGINT NOT NULL REFERENCES players(user_id),
    player_one_seed INTEGER NOT NULL,
    player_two_seed INTEGER NOT NULL,
    player_one_wins INTEGER NOT NULL DEFAULT 0,
    player_two_wins INTEGER NOT NULL DEFAULT 0,
    player_one_present INTEGER NOT NULL DEFAULT 0
        CHECK (player_one_present IN (0, 1)),
    player_two_present INTEGER NOT NULL DEFAULT 0
        CHECK (player_two_present IN (0, 1)),
    winner_id BIGINT REFERENCES players(user_id),
    status TEXT NOT NULL DEFAULT 'active',
    snapshot_one_json JSONB,
    snapshot_two_json JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    UNIQUE (club_id, month_key, round_key, bracket_slot),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_games (
    club_id BIGINT NOT NULL,
    race_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    game_type TEXT NOT NULL,
    series_id BIGINT REFERENCES ura_series(series_id),
    player_one_id BIGINT NOT NULL REFERENCES players(user_id),
    player_two_id BIGINT NOT NULL REFERENCES players(user_id),
    winner_id BIGINT NOT NULL REFERENCES players(user_id),
    player_one_game_number INTEGER,
    player_two_game_number INTEGER,
    metrics_json JSONB,
    completed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, race_id),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_reports (
    club_id BIGINT NOT NULL,
    report_key TEXT NOT NULL,
    month_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    content JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    posted_at TIMESTAMPTZ,
    PRIMARY KEY (club_id, report_key),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_nonresponses (
    club_id BIGINT NOT NULL,
    challenge_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    series_id BIGINT NOT NULL REFERENCES ura_series(series_id),
    challenger_id BIGINT NOT NULL REFERENCES players(user_id),
    opponent_id BIGINT NOT NULL REFERENCES players(user_id),
    expired_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, challenge_id),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_rewards (
    club_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    user_id BIGINT NOT NULL REFERENCES players(user_id),
    reward_key TEXT NOT NULL,
    amount BIGINT NOT NULL DEFAULT 0,
    granted_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, month_key, user_id, reward_key),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE TABLE ura_uma_stats (
    club_id BIGINT NOT NULL,
    month_key TEXT NOT NULL,
    stage TEXT NOT NULL,
    user_id BIGINT NOT NULL REFERENCES players(user_id),
    trainee_card_id BIGINT NOT NULL,
    display_name TEXT NOT NULL,
    appearances INTEGER NOT NULL DEFAULT 0,
    individual_wins INTEGER NOT NULL DEFAULT 0,
    finish_total DOUBLE PRECISION NOT NULL DEFAULT 0,
    distance_total DOUBLE PRECISION NOT NULL DEFAULT 0,
    turn_total INTEGER NOT NULL DEFAULT 0,
    push_impact INTEGER NOT NULL DEFAULT 0,
    successful_actions INTEGER NOT NULL DEFAULT 0,
    comeback_wins INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (club_id, month_key, stage, user_id, trainee_card_id),
    FOREIGN KEY (club_id, month_key)
        REFERENCES ura_seasons(club_id, month_key) ON DELETE CASCADE
);

CREATE INDEX ura_games_month
ON ura_games(club_id, month_key, game_type);
CREATE INDEX ura_series_month_round
ON ura_series(club_id, month_key, round_key, bracket_slot);

COMMIT;
