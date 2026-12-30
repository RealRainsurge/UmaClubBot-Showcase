"""Versioned SQLite schema used by :mod:`Game.migrations`.

The version-one schema represents the final single-club schema immediately
before Phase 1. It contains no player or club data.
"""


SQLITE_BASELINE_SQL = r"""
CREATE TABLE players (
    user_id INTEGER PRIMARY KEY,
    club_viewer_id TEXT,
    display_name TEXT NOT NULL,
    carats INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    economy_started_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    races_played INTEGER NOT NULL DEFAULT 0 CHECK (races_played >= 0),
    races_won INTEGER NOT NULL DEFAULT 0 CHECK (races_won >= 0),
    races_lost INTEGER NOT NULL DEFAULT 0 CHECK (races_lost >= 0),
    races_drawn INTEGER NOT NULL DEFAULT 0 CHECK (races_drawn >= 0),
    viewer_id TEXT,
    last_viewer_id TEXT,
    tournament_games INTEGER NOT NULL DEFAULT 0,
    tournament_wins INTEGER NOT NULL DEFAULT 0,
    tournament_losses INTEGER NOT NULL DEFAULT 0,
    championships INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE carat_transactions (
    transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,
    balance_before INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    reason TEXT NOT NULL,
    reference_type TEXT,
    reference_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_carat_transactions_user
ON carat_transactions(user_id, transaction_id DESC);
CREATE UNIQUE INDEX idx_unique_carat_reward_reference
ON carat_transactions(user_id, reference_type, reference_id)
WHERE reference_type IS NOT NULL AND reference_id IS NOT NULL;

CREATE TABLE trainee_inventory (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id INTEGER NOT NULL,
    copies_owned INTEGER NOT NULL DEFAULT 0 CHECK (copies_owned >= 0),
    duplicates_spent INTEGER NOT NULL DEFAULT 0 CHECK (duplicates_spent >= 0),
    current_stars INTEGER NOT NULL CHECK (current_stars BETWEEN 1 AND 5),
    base_stars INTEGER NOT NULL CHECK (base_stars BETWEEN 1 AND 3),
    first_obtained_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE support_inventory (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    support_id INTEGER NOT NULL,
    copies_owned INTEGER NOT NULL DEFAULT 0 CHECK (copies_owned >= 0),
    crystal_uncaps_used INTEGER NOT NULL DEFAULT 0
        CHECK (crystal_uncaps_used >= 0),
    first_obtained_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, support_id)
);

CREATE TABLE items (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    item_key TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, item_key)
);

CREATE TABLE teams (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    slot_number INTEGER NOT NULL CHECK (slot_number BETWEEN 1 AND 3),
    trainee_card_id INTEGER,
    updated_at TEXT NOT NULL,
    cached_speed INTEGER NOT NULL DEFAULT 0,
    cached_stamina INTEGER NOT NULL DEFAULT 0,
    cached_power INTEGER NOT NULL DEFAULT 0,
    cached_guts INTEGER NOT NULL DEFAULT 0,
    cached_wit INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, slot_number),
    FOREIGN KEY (user_id, trainee_card_id)
        REFERENCES trainee_inventory(user_id, card_id) ON DELETE SET NULL
);

CREATE TABLE support_decks (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    team_slot INTEGER NOT NULL CHECK (team_slot BETWEEN 1 AND 3),
    deck_slot INTEGER NOT NULL CHECK (deck_slot BETWEEN 1 AND 6),
    support_id INTEGER,
    limit_break INTEGER CHECK (limit_break IS NULL OR limit_break BETWEEN 0 AND 4),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, team_slot, deck_slot),
    FOREIGN KEY (user_id, support_id)
        REFERENCES support_inventory(user_id, support_id) ON DELETE SET NULL
);

CREATE TABLE exchange_points (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    gacha_type TEXT NOT NULL CHECK (gacha_type IN ('trainee', 'support')),
    banner_number INTEGER NOT NULL CHECK (banner_number >= 1),
    points INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, gacha_type, banner_number)
);

CREATE TABLE daily_claims (
    claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    checkpoint_id TEXT NOT NULL,
    checkpoint_date TEXT NOT NULL,
    fan_gain INTEGER NOT NULL,
    reward_tier TEXT NOT NULL,
    reward_data TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    UNIQUE (user_id, checkpoint_id)
);

CREATE TABLE reward_history (
    reward_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    reward_type TEXT NOT NULL,
    reward_tier TEXT,
    reward_data TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE challenges (
    challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    challenger_id INTEGER NOT NULL REFERENCES players(user_id),
    opponent_id INTEGER NOT NULL REFERENCES players(user_id),
    wager INTEGER NOT NULL DEFAULT 0 CHECK (wager >= 0),
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'accepted', 'declined', 'cancelled',
                   'expired', 'completed')
    ),
    created_at TEXT NOT NULL,
    expires_at TEXT,
    resolved_at TEXT,
    challenge_type TEXT NOT NULL DEFAULT 'race',
    practice_surface TEXT,
    practice_distance INTEGER,
    practice_venue TEXT,
    league_month TEXT,
    league_series_id INTEGER,
    league_game_number INTEGER,
    league_challenger_game_number INTEGER,
    league_opponent_game_number INTEGER,
    CHECK (challenger_id != opponent_id)
);

CREATE TABLE races (
    race_id INTEGER PRIMARY KEY AUTOINCREMENT,
    challenge_id INTEGER REFERENCES challenges(challenge_id),
    player_one_id INTEGER NOT NULL REFERENCES players(user_id),
    player_two_id INTEGER NOT NULL REFERENCES players(user_id),
    winner_id INTEGER REFERENCES players(user_id),
    wager INTEGER NOT NULL DEFAULT 0 CHECK (wager >= 0),
    surface TEXT,
    distance_category TEXT,
    distance_meters INTEGER,
    race_data TEXT,
    status TEXT NOT NULL CHECK (
        status IN ('preparing', 'active', 'completed', 'cancelled')
    ),
    started_at TEXT,
    completed_at TEXT,
    venue TEXT
);

CREATE TABLE pal_support_allocations (
    user_id INTEGER NOT NULL,
    team_slot INTEGER NOT NULL,
    deck_slot INTEGER NOT NULL,
    support_id INTEGER NOT NULL,
    speed INTEGER NOT NULL DEFAULT 0,
    stamina INTEGER NOT NULL DEFAULT 0,
    power INTEGER NOT NULL DEFAULT 0,
    guts INTEGER NOT NULL DEFAULT 0,
    wit INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, team_slot, deck_slot)
);

CREATE TABLE raid_rotation (
    week_key TEXT PRIMARY KEY,
    boss_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE world_boss_rotation (
    month_key TEXT PRIMARY KEY,
    boss_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE raid_attempts (
    user_id INTEGER NOT NULL,
    raid_date TEXT NOT NULL,
    attempts_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, raid_date)
);
CREATE TABLE raid_first_clears (
    user_id INTEGER NOT NULL,
    boss_id TEXT NOT NULL,
    cleared_at TEXT NOT NULL,
    PRIMARY KEY (user_id, boss_id)
);
CREATE TABLE player_titles (
    user_id INTEGER NOT NULL,
    title_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    image_filename TEXT,
    unlocked_at TEXT NOT NULL,
    unlock_requirement TEXT,
    PRIMARY KEY (user_id, title_key)
);
CREATE TABLE equipped_titles (
    user_id INTEGER PRIMARY KEY,
    title_key TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE bot_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);

CREATE TABLE active_attempt_reservations (
    mode TEXT NOT NULL CHECK (mode IN ('legend', 'raid')),
    session_id TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    attempt_date TEXT NOT NULL,
    consumed_at TEXT NOT NULL,
    PRIMARY KEY (mode, session_id, user_id)
);

CREATE TABLE trainee_held_items (
    user_id INTEGER NOT NULL,
    card_id INTEGER NOT NULL,
    item_key TEXT NOT NULL,
    item_data TEXT,
    equipped_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE daily_legend_rotation (
    legend_date TEXT PRIMARY KEY,
    card_id INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE daily_legend_progress (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    legend_date TEXT NOT NULL,
    attempts_used INTEGER NOT NULL DEFAULT 0 CHECK (attempts_used >= 0),
    cleared INTEGER NOT NULL DEFAULT 0 CHECK (cleared IN (0, 1)),
    reward_claimed INTEGER NOT NULL DEFAULT 0 CHECK (reward_claimed IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, legend_date)
);
CREATE TABLE legend_matchup_clears (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    legend_card_id INTEGER NOT NULL,
    challenger_char_id INTEGER NOT NULL,
    cleared_at TEXT NOT NULL,
    PRIMARY KEY (user_id, legend_card_id, challenger_char_id)
);

CREATE TABLE outing_fan_exchange (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    checkpoint_id TEXT NOT NULL,
    checkpoint_date TEXT NOT NULL,
    redeemed_fans INTEGER NOT NULL DEFAULT 0 CHECK (redeemed_fans >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, checkpoint_id)
);
CREATE TABLE fish_inventory (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    fish_key TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    lifetime_caught INTEGER NOT NULL DEFAULT 0 CHECK (lifetime_caught >= 0),
    first_caught_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, fish_key)
);
CREATE TABLE fishing_stats (
    user_id INTEGER PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
    total_fish_caught INTEGER NOT NULL DEFAULT 0 CHECK (total_fish_caught >= 0),
    perfect_casts INTEGER NOT NULL DEFAULT 0 CHECK (perfect_casts >= 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE fishing_sessions (
    session_id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    coin_cost INTEGER NOT NULL CHECK (coin_cost IN (1, 2)),
    board_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'cancelled')),
    selected_spot INTEGER,
    square_color TEXT,
    fish_key TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE UNIQUE INDEX idx_one_pending_fishing_session_per_user
ON fishing_sessions(user_id) WHERE status = 'pending';

CREATE TABLE game_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE processed_reward_reports (
    report_key TEXT PRIMARY KEY,
    report_type TEXT NOT NULL,
    processed_at TEXT NOT NULL
);
CREATE TABLE reward_corrections (
    original_transaction_id INTEGER PRIMARY KEY
        REFERENCES carat_transactions(transaction_id),
    reversal_transaction_id INTEGER NOT NULL UNIQUE
        REFERENCES carat_transactions(transaction_id),
    correction_reason TEXT NOT NULL,
    corrected_at TEXT NOT NULL
);

CREATE TABLE ura_seasons (
    month_key TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'regular_season',
    started_at TEXT NOT NULL,
    suspended_at TEXT,
    regular_finalized_at TEXT,
    tournament_created_at TEXT,
    completed_at TEXT,
    champion_id INTEGER,
    tournament_cancelled INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE ura_participants (
    month_key TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    distance_total REAL NOT NULL DEFAULT 0,
    turn_total INTEGER NOT NULL DEFAULT 0,
    current_streak INTEGER NOT NULL DEFAULT 0,
    seed INTEGER,
    joined_at TEXT NOT NULL,
    PRIMARY KEY (month_key, user_id)
);
CREATE TABLE ura_games (
    race_id INTEGER PRIMARY KEY,
    month_key TEXT NOT NULL,
    game_type TEXT NOT NULL,
    series_id INTEGER,
    player_one_id INTEGER NOT NULL,
    player_two_id INTEGER NOT NULL,
    winner_id INTEGER NOT NULL,
    player_one_game_number INTEGER,
    player_two_game_number INTEGER,
    metrics_json TEXT,
    completed_at TEXT NOT NULL
);
CREATE TABLE ura_series (
    series_id INTEGER PRIMARY KEY AUTOINCREMENT,
    month_key TEXT NOT NULL,
    round_key TEXT NOT NULL,
    bracket_slot INTEGER NOT NULL,
    player_one_id INTEGER NOT NULL,
    player_two_id INTEGER NOT NULL,
    player_one_seed INTEGER NOT NULL,
    player_two_seed INTEGER NOT NULL,
    player_one_wins INTEGER NOT NULL DEFAULT 0,
    player_two_wins INTEGER NOT NULL DEFAULT 0,
    player_one_present INTEGER NOT NULL DEFAULT 0,
    player_two_present INTEGER NOT NULL DEFAULT 0,
    winner_id INTEGER,
    status TEXT NOT NULL DEFAULT 'active',
    snapshot_one_json TEXT,
    snapshot_two_json TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE (month_key, round_key, bracket_slot)
);
CREATE TABLE ura_nonresponses (
    challenge_id INTEGER PRIMARY KEY,
    month_key TEXT NOT NULL,
    series_id INTEGER NOT NULL,
    challenger_id INTEGER NOT NULL,
    opponent_id INTEGER NOT NULL,
    expired_at TEXT NOT NULL
);
CREATE TABLE ura_rewards (
    month_key TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    reward_key TEXT NOT NULL,
    amount INTEGER NOT NULL DEFAULT 0,
    granted_at TEXT NOT NULL,
    PRIMARY KEY (month_key, user_id, reward_key)
);
CREATE TABLE ura_reports (
    report_key TEXT PRIMARY KEY,
    month_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    posted_at TEXT
);
CREATE TABLE ura_uma_stats (
    month_key TEXT NOT NULL,
    stage TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    trainee_card_id INTEGER NOT NULL,
    display_name TEXT NOT NULL,
    appearances INTEGER NOT NULL DEFAULT 0,
    individual_wins INTEGER NOT NULL DEFAULT 0,
    finish_total REAL NOT NULL DEFAULT 0,
    distance_total REAL NOT NULL DEFAULT 0,
    turn_total INTEGER NOT NULL DEFAULT 0,
    push_impact INTEGER NOT NULL DEFAULT 0,
    successful_actions INTEGER NOT NULL DEFAULT 0,
    comeback_wins INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (month_key, stage, user_id, trainee_card_id)
);
CREATE INDEX idx_ura_games_month ON ura_games(month_key, game_type);
CREATE INDEX idx_ura_series_month_round
ON ura_series(month_key, round_key, bracket_slot);
"""


SQLITE_STAR_PIECES_SQL = r"""
CREATE TABLE trainee_star_pieces (
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE star_piece_transactions (
    transaction_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    balance_before INTEGER NOT NULL CHECK (balance_before >= 0),
    balance_after INTEGER NOT NULL CHECK (balance_after >= 0),
    reason TEXT NOT NULL,
    reference_type TEXT,
    reference_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_star_piece_transactions_user
ON star_piece_transactions(user_id, transaction_id DESC);
CREATE UNIQUE INDEX idx_unique_star_piece_reward_reference
ON star_piece_transactions(user_id, card_id, reference_type, reference_id)
WHERE reference_type IS NOT NULL AND reference_id IS NOT NULL;

CREATE TABLE gacha_pull_history (
    pull_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    draw_id TEXT NOT NULL,
    result_index INTEGER NOT NULL CHECK (result_index >= 1),
    gacha_type TEXT NOT NULL CHECK (gacha_type IN ('trainee', 'support')),
    banner_number INTEGER NOT NULL CHECK (banner_number >= 1),
    card_id INTEGER NOT NULL,
    rarity INTEGER NOT NULL CHECK (rarity BETWEEN 1 AND 3),
    is_spotlight INTEGER NOT NULL DEFAULT 0
        CHECK (is_spotlight IN (0, 1)),
    was_duplicate INTEGER NOT NULL DEFAULT 0
        CHECK (was_duplicate IN (0, 1)),
    star_pieces_awarded INTEGER NOT NULL DEFAULT 0
        CHECK (star_pieces_awarded >= 0),
    payment_method TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (draw_id, result_index)
);
CREATE INDEX idx_gacha_pull_history_user
ON gacha_pull_history(user_id, pull_id DESC);

CREATE TABLE data_migration_log (
    migration_key TEXT PRIMARY KEY,
    summary_json TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
"""


SQLITE_URA_REPORT_DELIVERY_SQL = r"""
CREATE TABLE ura_report_delivery_claims (
    club_id INTEGER NOT NULL DEFAULT 1,
    report_key TEXT NOT NULL,
    claim_token TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    PRIMARY KEY (club_id, report_key),
    FOREIGN KEY (club_id, report_key)
        REFERENCES ura_reports(club_id, report_key) ON DELETE CASCADE
);
"""


SQLITE_MULTI_CLUB_CORE_SQL = r"""
CREATE TABLE clubs (
    club_id INTEGER PRIMARY KEY AUTOINCREMENT,
    circle_id TEXT UNIQUE,
    club_name TEXT NOT NULL,
    leader_viewer_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('migration_pending', 'pending', 'active', 'suspended',
                   'ownership_review', 'deletion_requested', 'deleted')
    ),
    timezone_name TEXT NOT NULL DEFAULT 'Asia/Ho_Chi_Minh',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    verified_at TEXT,
    suspended_at TEXT,
    deletion_requested_at TEXT
);

CREATE TABLE guild_installations (
    installation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL UNIQUE REFERENCES clubs(club_id) ON DELETE CASCADE,
    guild_id TEXT NOT NULL UNIQUE,
    verified_owner_discord_id TEXT,
    officer_role_id TEXT,
    bot_channel_id TEXT,
    weekly_channel_id TEXT,
    monthly_channel_id TEXT,
    member_status_channel_id TEXT,
    ura_league_channel_id TEXT,
    pass_quota INTEGER NOT NULL DEFAULT 21000000 CHECK (pass_quota > 0),
    warning_quota INTEGER NOT NULL DEFAULT 18000000 CHECK (warning_quota >= 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'active', 'suspended', 'ownership_review',
                   'deletion_requested', 'deleted')
    ),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    verified_at TEXT,
    CHECK (warning_quota < pass_quota)
);

CREATE TABLE trainer_links (
    link_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    linked_at TEXT NOT NULL,
    unlinked_at TEXT,
    UNIQUE (user_id, linked_at)
);
CREATE UNIQUE INDEX idx_one_active_link_per_user
ON trainer_links(user_id) WHERE unlinked_at IS NULL;
CREATE UNIQUE INDEX idx_one_active_link_per_viewer
ON trainer_links(viewer_id) WHERE unlinked_at IS NULL;

CREATE TABLE club_memberships (
    membership_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    trainer_name TEXT NOT NULL,
    joined_at TEXT NOT NULL,
    left_at TEXT,
    last_synced_at TEXT,
    UNIQUE (club_id, viewer_id, joined_at)
);
CREATE UNIQUE INDEX idx_one_active_club_per_viewer
ON club_memberships(viewer_id) WHERE left_at IS NULL;
CREATE INDEX idx_active_members_by_club
ON club_memberships(club_id, trainer_name) WHERE left_at IS NULL;

CREATE TABLE club_membership_events (
    membership_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('joined', 'left', 'rejoined')),
    trainer_name TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source_snapshot_id INTEGER
);

CREATE TABLE club_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    snapshot_type TEXT NOT NULL CHECK (
        snapshot_type IN ('current', 'historical_final', 'manual_repair')
    ),
    source_updated_at TEXT,
    payload_json TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    finalized_at TEXT,
    UNIQUE (club_id, period_key, snapshot_type)
);

CREATE TABLE club_sync_state (
    club_id INTEGER PRIMARY KEY REFERENCES clubs(club_id) ON DELETE CASCADE,
    last_attempted_at TEXT,
    last_succeeded_at TEXT,
    last_source_updated_at TEXT,
    last_error TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK (consecutive_failures >= 0),
    current_period_key TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE club_reports (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    report_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    content_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    posted_at TEXT,
    channel_id TEXT,
    message_id TEXT,
    PRIMARY KEY (club_id, report_key)
);

CREATE TABLE club_discipline_records (
    discipline_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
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
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE INDEX idx_club_discipline_period
ON club_discipline_records(club_id, period_key, record_type, status);

CREATE TABLE club_ownership_verifications (
    verification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    requested_by_discord_id TEXT NOT NULL,
    expected_leader_viewer_id TEXT NOT NULL,
    verification_phrase TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('pending', 'verified', 'expired', 'rejected')
    ),
    requested_at TEXT NOT NULL,
    verified_at TEXT,
    expires_at TEXT
);

CREATE TABLE club_audit_log (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER REFERENCES clubs(club_id) ON DELETE SET NULL,
    installation_id INTEGER REFERENCES guild_installations(installation_id)
        ON DELETE SET NULL,
    actor_discord_id TEXT,
    event_type TEXT NOT NULL,
    target_type TEXT,
    target_id TEXT,
    details_json TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX idx_club_audit_time
ON club_audit_log(club_id, created_at DESC);

CREATE TABLE club_reward_entitlements (
    entitlement_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    source_club_id INTEGER NOT NULL REFERENCES clubs(club_id),
    reward_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    reward_key TEXT NOT NULL,
    granted_at TEXT NOT NULL,
    UNIQUE (user_id, reward_type, period_key, reward_key)
);
"""


SQLITE_UMA_MOE_PROVIDER_SQL = r"""
CREATE TABLE uma_moe_circle_cache (
    circle_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    club_id INTEGER REFERENCES clubs(club_id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    provider_last_updated_at TEXT,
    provider_last_live_update_at TEXT,
    fetched_at TEXT NOT NULL,
    live_data_age_seconds REAL,
    roster_data_age_seconds REAL,
    response_status INTEGER NOT NULL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0),
    next_eligible_refresh_at TEXT NOT NULL,
    last_error_kind TEXT,
    last_error TEXT,
    finalized_at TEXT,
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
    club_id INTEGER REFERENCES clubs(club_id) ON DELETE CASCADE,
    response_status INTEGER,
    consecutive_failures INTEGER NOT NULL DEFAULT 1
        CHECK (consecutive_failures >= 1),
    next_eligible_refresh_at TEXT NOT NULL,
    last_error_kind TEXT NOT NULL,
    last_error TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (circle_id, period_key)
);
CREATE INDEX idx_uma_moe_backoff_refresh
ON uma_moe_refresh_backoff(next_eligible_refresh_at);

CREATE TABLE uma_moe_request_events (
    request_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    circle_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    status_code INTEGER,
    outcome TEXT NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number >= 1),
    latency_ms REAL NOT NULL CHECK (latency_ms >= 0)
);
CREATE INDEX idx_uma_moe_requests_time
ON uma_moe_request_events(requested_at);
CREATE INDEX idx_uma_moe_requests_circle_time
ON uma_moe_request_events(circle_id, requested_at);

ALTER TABLE club_sync_state ADD COLUMN last_response_status INTEGER;
ALTER TABLE club_sync_state ADD COLUMN next_eligible_refresh_at TEXT;
ALTER TABLE club_sync_state ADD COLUMN last_cache_age_seconds REAL;
"""


SQLITE_CLUB_STATE_SQL = r"""
CREATE TABLE club_member_state (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    trainer_name TEXT NOT NULL,
    membership_status TEXT NOT NULL DEFAULT 'active',
    payload_json TEXT NOT NULL,
    source_updated_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);
CREATE INDEX idx_club_member_state_name
ON club_member_state(club_id, trainer_name COLLATE NOCASE);
CREATE INDEX idx_club_member_state_status
ON club_member_state(club_id, membership_status);

CREATE TABLE club_weekly_state (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    week_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_snapshot_id INTEGER REFERENCES club_snapshots(snapshot_id),
    finalized_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, period_key, week_key)
);

CREATE TABLE club_strike_state (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);

CREATE TABLE club_monthly_award_state (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    counters_applied_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, period_key)
);

CREATE TABLE club_rank_history (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    rank INTEGER,
    source_snapshot_id INTEGER REFERENCES club_snapshots(snapshot_id),
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (club_id, period_key)
);

CREATE TABLE club_future_excuses (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    starts_on TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (club_id, viewer_id)
);

CREATE TABLE club_report_delivery_claims (
    club_id INTEGER NOT NULL,
    report_key TEXT NOT NULL,
    claim_token TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    PRIMARY KEY (club_id, report_key),
    FOREIGN KEY (club_id, report_key)
        REFERENCES club_reports(club_id, report_key) ON DELETE CASCADE
);

CREATE TABLE club_membership_event_deliveries (
    membership_event_id INTEGER PRIMARY KEY
        REFERENCES club_membership_events(membership_event_id) ON DELETE CASCADE,
    claim_token TEXT,
    claimed_at TEXT,
    delivered_at TEXT,
    channel_id TEXT,
    message_id TEXT
);

CREATE TABLE club_legacy_imports (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    source_digest TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (club_id, source_name)
);
"""


SQLITE_CLUB_REWARD_MARKERS_SQL = r"""
CREATE TABLE club_processed_reward_reports (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    report_key TEXT NOT NULL,
    report_type TEXT NOT NULL,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (club_id, report_key)
);
INSERT OR IGNORE INTO club_processed_reward_reports (
    club_id, report_key, report_type, processed_at
)
SELECT 1, report_key, report_type, processed_at
FROM processed_reward_reports;
"""


SQLITE_PHASE4_LEGACY_COMPLETENESS_SQL = r"""
CREATE TABLE club_monthly_discipline_state (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    strike_count INTEGER NOT NULL DEFAULT 0 CHECK (strike_count >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, period_key)
);
"""


SQLITE_CLUB_VERIFICATION_SQL = r"""
CREATE TABLE club_verification_applications (
    application_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL UNIQUE
        REFERENCES clubs(club_id) ON DELETE CASCADE,
    installation_id INTEGER NOT NULL UNIQUE
        REFERENCES guild_installations(installation_id) ON DELETE CASCADE,
    circle_id TEXT NOT NULL UNIQUE,
    intended_guild_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'flagged', 'verified', 'rejected',
                   'cancelled', 'ownership_review')
    ),
    created_by_discord_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    decided_at TEXT,
    CHECK (length(circle_id) BETWEEN 1 AND 20),
    CHECK (length(intended_guild_id) BETWEEN 1 AND 32)
);

CREATE TABLE club_verification_attempts (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL
        REFERENCES club_verification_applications(application_id)
        ON DELETE CASCADE,
    applicant_discord_id TEXT NOT NULL,
    applicant_username TEXT NOT NULL,
    resolved_leader_viewer_id TEXT,
    verification_method TEXT CHECK (
        verification_method IS NULL OR verification_method IN (
            'discord_id', 'discord_username', 'flagged'
        )
    ),
    outcome TEXT NOT NULL CHECK (
        outcome IN ('verified', 'flagged', 'identity_mismatch',
                    'invalid_comment', 'provider_error', 'stale_application',
                    'guild_unavailable', 'rate_limited', 'rejected')
    ),
    provider_fetched_at TEXT,
    attempted_at TEXT NOT NULL,
    decision_at TEXT,
    decided_by_discord_id TEXT,
    owner_dm_status TEXT CHECK (
        owner_dm_status IS NULL OR owner_dm_status IN (
            'pending', 'sent', 'failed', 'not_required'
        )
    ),
    failure_code TEXT
);
CREATE INDEX idx_club_verification_attempt_applicant
ON club_verification_attempts(applicant_discord_id, attempted_at DESC);
CREATE INDEX idx_club_verification_attempt_application
ON club_verification_attempts(application_id, attempted_at DESC);

CREATE TABLE club_verification_claims (
    application_id INTEGER PRIMARY KEY
        REFERENCES club_verification_applications(application_id)
        ON DELETE CASCADE,
    claim_token TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE club_ownership_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    installation_id INTEGER NOT NULL
        REFERENCES guild_installations(installation_id) ON DELETE CASCADE,
    previous_leader_viewer_id TEXT,
    detected_leader_viewer_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'verified', 'rejected', 'cancelled')
    ),
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    resolved_by_discord_id TEXT,
    notification_claim_token TEXT,
    notification_claimed_at TEXT,
    owner_notified_at TEXT,
    bot_owner_notified_at TEXT
);
CREATE UNIQUE INDEX idx_one_pending_ownership_review
ON club_ownership_reviews(club_id) WHERE status = 'pending';

INSERT INTO club_verification_applications (
    club_id, installation_id, circle_id, intended_guild_id, status,
    created_by_discord_id, created_at, updated_at, decided_at
)
SELECT
    c.club_id,
    gi.installation_id,
    c.circle_id,
    gi.guild_id,
    CASE
        WHEN c.status = 'ownership_review'
          OR gi.status = 'ownership_review' THEN 'ownership_review'
        WHEN c.verified_at IS NOT NULL
          AND gi.verified_owner_discord_id IS NOT NULL THEN 'verified'
        ELSE 'pending'
    END,
    COALESCE(gi.verified_owner_discord_id, '0'),
    COALESCE(c.created_at, gi.created_at),
    CASE
        WHEN c.updated_at >= gi.updated_at THEN c.updated_at
        ELSE gi.updated_at
    END,
    CASE
        WHEN c.verified_at IS NOT NULL
          AND gi.verified_owner_discord_id IS NOT NULL
          THEN COALESCE(gi.verified_at, c.verified_at)
        ELSE NULL
    END
FROM clubs AS c
JOIN guild_installations AS gi ON gi.club_id = c.club_id
WHERE c.circle_id IS NOT NULL;
"""


SQLITE_WARNING_ZONE_MODE_SQL = r"""
ALTER TABLE guild_installations
ADD COLUMN warning_zone_enabled INTEGER NOT NULL DEFAULT 1
CHECK (warning_zone_enabled IN (0, 1));
"""


SQLITE_CLUB_POLICY_SQL = r"""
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
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    period_key TEXT NOT NULL,
    week_key TEXT NOT NULL,
    base_pass_quota INTEGER NOT NULL CHECK (base_pass_quota > 0),
    base_warning_quota INTEGER NOT NULL CHECK (base_warning_quota >= 0),
    warning_zone_enabled INTEGER NOT NULL DEFAULT 1
        CHECK (warning_zone_enabled IN (0, 1)),
    effective_pass_quota INTEGER NOT NULL CHECK (effective_pass_quota > 0),
    effective_warning_quota INTEGER NOT NULL
        CHECK (effective_warning_quota >= 0),
    coverage_surcharge INTEGER NOT NULL DEFAULT 0
        CHECK (coverage_surcharge >= 0),
    coverage_source_period_key TEXT,
    coverage_source_week_key TEXT,
    consecutive_strikes_to_flag INTEGER NOT NULL
        CHECK (consecutive_strikes_to_flag > 0),
    overtime_rank_threshold INTEGER
        CHECK (overtime_rank_threshold IS NULL OR overtime_rank_threshold > 0),
    calculated_at TEXT NOT NULL,
    finalized_at TEXT,
    PRIMARY KEY (club_id, period_key, week_key)
);
CREATE INDEX idx_club_week_policy_finalized
ON club_week_policy_snapshots(club_id, finalized_at, period_key, week_key);
"""


SQLITE_GAME_COMMAND_CHANNEL_SQL = r"""
-- Keep existing installations behaviourally unchanged: their original bot
-- channel remains the game channel until an owner deliberately separates it.
ALTER TABLE guild_installations
ADD COLUMN game_channel_id TEXT;

UPDATE guild_installations
SET game_channel_id = bot_channel_id
WHERE game_channel_id IS NULL;
"""


SQLITE_CLUB_ONBOARDING_STATE_SQL = r"""
-- A club's first successful roster sync is a baseline, not a sequence of
-- player joins.  Persist that fact independently of the membership rows so a
-- genuinely empty club can still announce a later first join.
CREATE TABLE club_onboarding_state (
    club_id INTEGER PRIMARY KEY REFERENCES clubs(club_id) ON DELETE CASCADE,
    membership_baselined_at TEXT,
    membership_baseline_member_count INTEGER NOT NULL DEFAULT 0
        CHECK (membership_baseline_member_count >= 0),
    historical_backfill_started_at TEXT,
    historical_backfill_completed_at TEXT,
    historical_backfill_last_attempt_at TEXT
);
"""


SQLITE_HISTORICAL_ONBOARDING_REWARDS_SQL = r"""
-- Historical onboarding reports are processed before every player necessarily
-- has a Discord game account.  Preserve those earned monthly rewards by
-- viewer ID and grant them exactly once when that trainer is linked later.
CREATE TABLE club_pending_historical_rewards (
    pending_reward_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    reward_type TEXT NOT NULL,
    period_key TEXT NOT NULL,
    reward_key TEXT NOT NULL,
    amount INTEGER NOT NULL CHECK (amount > 0),
    reason TEXT NOT NULL,
    reward_data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (source_club_id, viewer_id, reward_key)
);
CREATE INDEX idx_pending_historical_rewards_viewer
ON club_pending_historical_rewards(viewer_id, source_club_id, period_key);
"""


SQLITE_PROVIDER_ARCHIVE_ALERTS_SQL = r"""
CREATE TABLE club_provider_archive_notifications (
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    recipient_discord_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'claimed', 'sent', 'failed')),
    claim_token TEXT,
    claimed_at TEXT,
    sent_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (club_id, recipient_discord_id)
);
CREATE INDEX idx_provider_archive_notifications_status
ON club_provider_archive_notifications(status, updated_at);
"""


SQLITE_CLUB_SNAPSHOT_MIGRATIONS_SQL = r"""
CREATE TABLE club_snapshot_migrations (
    migration_key TEXT PRIMARY KEY,
    club_id INTEGER NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    source_database_sha256 TEXT NOT NULL,
    source_manifest_sha256 TEXT NOT NULL,
    protected_fingerprint TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
CREATE INDEX idx_club_snapshot_migrations_club
ON club_snapshot_migrations(club_id, applied_at);
"""


SQLITE_DISPLAYED_SUPPORT_CARDS_SQL = r"""
CREATE TABLE displayed_support_cards (
    user_id INTEGER PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
    viewer_id TEXT NOT NULL,
    support_id INTEGER NOT NULL,
    limit_break INTEGER NOT NULL CHECK (limit_break BETWEEN 0 AND 4),
    provider_fetched_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX idx_displayed_support_cards_viewer
ON displayed_support_cards(viewer_id);
CREATE INDEX idx_displayed_support_cards_support
ON displayed_support_cards(support_id);
"""
