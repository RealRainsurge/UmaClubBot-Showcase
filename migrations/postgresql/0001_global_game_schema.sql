-- Generated from Game/migration_sql.py by scripts/generate_postgresql_baseline.py.
-- Global player/game tables only; club and URA scope begins in 0002.
-- Do not edit this generated migration by hand.

BEGIN;

CREATE TABLE players (
    user_id BIGINT PRIMARY KEY,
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
    transaction_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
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
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id BIGINT NOT NULL,
    copies_owned INTEGER NOT NULL DEFAULT 0 CHECK (copies_owned >= 0),
    duplicates_spent INTEGER NOT NULL DEFAULT 0 CHECK (duplicates_spent >= 0),
    current_stars INTEGER NOT NULL CHECK (current_stars BETWEEN 1 AND 5),
    base_stars INTEGER NOT NULL CHECK (base_stars BETWEEN 1 AND 3),
    first_obtained_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE support_inventory (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    support_id BIGINT NOT NULL,
    copies_owned INTEGER NOT NULL DEFAULT 0 CHECK (copies_owned >= 0),
    crystal_uncaps_used INTEGER NOT NULL DEFAULT 0
        CHECK (crystal_uncaps_used >= 0),
    first_obtained_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, support_id)
);

CREATE TABLE items (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    item_key TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, item_key)
);

CREATE TABLE teams (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    slot_number INTEGER NOT NULL CHECK (slot_number BETWEEN 1 AND 3),
    trainee_card_id BIGINT,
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
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    team_slot INTEGER NOT NULL CHECK (team_slot BETWEEN 1 AND 3),
    deck_slot INTEGER NOT NULL CHECK (deck_slot BETWEEN 1 AND 6),
    support_id BIGINT,
    limit_break INTEGER CHECK (limit_break IS NULL OR limit_break BETWEEN 0 AND 4),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, team_slot, deck_slot),
    FOREIGN KEY (user_id, support_id)
        REFERENCES support_inventory(user_id, support_id) ON DELETE SET NULL
);

CREATE TABLE exchange_points (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    gacha_type TEXT NOT NULL CHECK (gacha_type IN ('trainee', 'support')),
    banner_number INTEGER NOT NULL CHECK (banner_number >= 1),
    points INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, gacha_type, banner_number)
);

CREATE TABLE daily_claims (
    claim_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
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
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    reward_type TEXT NOT NULL,
    reward_tier TEXT,
    reward_data TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE challenges (
    challenge_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    challenger_id BIGINT NOT NULL REFERENCES players(user_id),
    opponent_id BIGINT NOT NULL REFERENCES players(user_id),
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
    league_series_id BIGINT,
    league_game_number INTEGER,
    league_challenger_game_number INTEGER,
    league_opponent_game_number INTEGER,
    CHECK (challenger_id != opponent_id)
);

CREATE TABLE races (
    race_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    challenge_id BIGINT REFERENCES challenges(challenge_id),
    player_one_id BIGINT NOT NULL REFERENCES players(user_id),
    player_two_id BIGINT NOT NULL REFERENCES players(user_id),
    winner_id BIGINT REFERENCES players(user_id),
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
    user_id BIGINT NOT NULL,
    team_slot INTEGER NOT NULL,
    deck_slot INTEGER NOT NULL,
    support_id BIGINT NOT NULL,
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
    user_id BIGINT NOT NULL,
    raid_date TEXT NOT NULL,
    attempts_used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, raid_date)
);
CREATE TABLE raid_first_clears (
    user_id BIGINT NOT NULL,
    boss_id TEXT NOT NULL,
    cleared_at TEXT NOT NULL,
    PRIMARY KEY (user_id, boss_id)
);
CREATE TABLE player_titles (
    user_id BIGINT NOT NULL,
    title_key TEXT NOT NULL,
    display_name TEXT NOT NULL,
    image_filename TEXT,
    unlocked_at TEXT NOT NULL,
    unlock_requirement TEXT,
    PRIMARY KEY (user_id, title_key)
);
CREATE TABLE equipped_titles (
    user_id BIGINT PRIMARY KEY,
    title_key TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE bot_settings (
    setting_key TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by BIGINT
);

CREATE TABLE active_attempt_reservations (
    mode TEXT NOT NULL CHECK (mode IN ('legend', 'raid')),
    session_id TEXT NOT NULL,
    user_id BIGINT NOT NULL,
    attempt_date TEXT NOT NULL,
    consumed_at TEXT NOT NULL,
    PRIMARY KEY (mode, session_id, user_id)
);

CREATE TABLE trainee_held_items (
    user_id BIGINT NOT NULL,
    card_id BIGINT NOT NULL,
    item_key TEXT NOT NULL,
    item_data TEXT,
    equipped_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE daily_legend_rotation (
    legend_date TEXT PRIMARY KEY,
    card_id BIGINT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE daily_legend_progress (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    legend_date TEXT NOT NULL,
    attempts_used INTEGER NOT NULL DEFAULT 0 CHECK (attempts_used >= 0),
    cleared INTEGER NOT NULL DEFAULT 0 CHECK (cleared IN (0, 1)),
    reward_claimed INTEGER NOT NULL DEFAULT 0 CHECK (reward_claimed IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, legend_date)
);
CREATE TABLE legend_matchup_clears (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    legend_card_id BIGINT NOT NULL,
    challenger_char_id BIGINT NOT NULL,
    cleared_at TEXT NOT NULL,
    PRIMARY KEY (user_id, legend_card_id, challenger_char_id)
);

CREATE TABLE outing_fan_exchange (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    checkpoint_id TEXT NOT NULL,
    checkpoint_date TEXT NOT NULL,
    redeemed_fans INTEGER NOT NULL DEFAULT 0 CHECK (redeemed_fans >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, checkpoint_id)
);
CREATE TABLE fish_inventory (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    fish_key TEXT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    lifetime_caught INTEGER NOT NULL DEFAULT 0 CHECK (lifetime_caught >= 0),
    first_caught_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, fish_key)
);
CREATE TABLE fishing_stats (
    user_id BIGINT PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
    total_fish_caught INTEGER NOT NULL DEFAULT 0 CHECK (total_fish_caught >= 0),
    perfect_casts INTEGER NOT NULL DEFAULT 0 CHECK (perfect_casts >= 0),
    updated_at TEXT NOT NULL
);
CREATE TABLE fishing_sessions (
    session_id TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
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
    original_transaction_id BIGINT PRIMARY KEY
        REFERENCES carat_transactions(transaction_id),
    reversal_transaction_id BIGINT NOT NULL UNIQUE
        REFERENCES carat_transactions(transaction_id),
    correction_reason TEXT NOT NULL,
    corrected_at TEXT NOT NULL
);




CREATE TABLE trainee_star_pieces (
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id BIGINT NOT NULL,
    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, card_id)
);

CREATE TABLE star_piece_transactions (
    transaction_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    card_id BIGINT NOT NULL,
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
    pull_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    draw_id TEXT NOT NULL,
    result_index INTEGER NOT NULL CHECK (result_index >= 1),
    gacha_type TEXT NOT NULL CHECK (gacha_type IN ('trainee', 'support')),
    banner_number INTEGER NOT NULL CHECK (banner_number >= 1),
    card_id BIGINT NOT NULL,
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

COMMIT;
