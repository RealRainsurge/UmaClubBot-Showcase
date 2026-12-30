"""
Central configuration for the persistent UmaClubBot game.

Keep adjustable balance values here instead of scattering them
across commands, database code, gacha logic, and the race engine.
"""

# =========================================================
# GENERAL ECONOMY AND ACCOUNT RULES
# =========================================================

# New Discord accounts begin with no Carats. Existing player balances are
# preserved by the database and are never rewritten by this setting.
STARTING_CARATS = 0

CARATS_PER_PULL = 150

TEN_PULL_COST = CARATS_PER_PULL * 10

EXCHANGE_COST = 200

ALLOW_NEGATIVE_CARAT_BALANCE = False

# Set this when the persistent economy officially launches.
# Reports from before this moment must never grant retroactive rewards.
ECONOMY_LAUNCH_TIMESTAMP = None


# =========================================================
# TEAM, DECK, AND STAT LIMITS
# =========================================================

TEAM_SIZE = 3

SUPPORTS_PER_TRAINEE = 6

MAX_STAT = 1200

# Race-engine soft cap for NPC/custom stats. Values above 1,200 still
# matter, but only at half effectiveness. Player build stats remain capped
# separately by MAX_STAT.
RACE_STAT_SOFT_CAP = 1200.0
RACE_STAT_POST_CAP_EFFECTIVENESS = 0.50

# Recover restores this fraction of maximum stamina on a successful action.
RECOVER_STAMINA_FRACTION = 0.55

# A failed Recover still restores a small amount rather than doing nothing.
FAILED_RECOVER_STAMINA_FRACTION = 0.15

# Run and player-owned active skills retain this fraction of their expected
# movement when their Wit check fails.
FAILED_MOVEMENT_FRACTION = 0.20

STAT_NAMES = (
    "speed",
    "stamina",
    "power",
    "guts",
    "wit",
)


# =========================================================
# TRAINEE STAR UPGRADES
# =========================================================

MAX_TRAINEE_STARS = 5

# Star Pieces are tied to a specific trainee card/version.
TRAINEE_DUPLICATE_STAR_PIECES = {
    1: 5,
    2: 10,
    3: 60,
}

TRAINEE_SPOTLIGHT_THREE_STAR_PIECES = 90

TRAINEE_UNLOCK_STAR_PIECE_COSTS = {
    1: 25,
    2: 50,
    3: 150,
}

TRAINEE_STAR_UPGRADE_COSTS = {
    1: 50,
    2: 100,
    3: 200,
    4: 300,
}


# =========================================================
# SUPPORT LIMIT BREAKS AND COPY ALLOCATION
# =========================================================

MIN_SUPPORT_LIMIT_BREAK = 0

MAX_SUPPORT_LIMIT_BREAK = 4

# Copies consumed by one allocated instance at each limit-break level.
# 1 copy = 0LB, while 5 copies = 4LB / MLB.
SUPPORT_COPIES_PER_LIMIT_BREAK = {
    0: 1,
    1: 2,
    2: 3,
    3: 4,
    4: 5,
}

# Compatibility alias used by the deck-allocation module.
COPIES_REQUIRED_PER_LIMIT_BREAK = SUPPORT_COPIES_PER_LIMIT_BREAK

SUPPORT_RARITY_NAMES = {
    1: "R",
    2: "SR",
    3: "SSR",
}


# =========================================================
# SUPPORT CARD STRENGTH
# =========================================================

# Strength relative to an MLB SSR support card.
# R 4LB equals SR 1LB. SR 4LB equals SSR MLB.
SUPPORT_STRENGTH_MULTIPLIERS = {
    1: {  # R
        0: 0.25,
        1: 0.32,
        2: 0.39,
        3: 0.46,
        4: 0.53,
    },
    2: {  # SR
        0: 0.46,
        1: 0.53,
        2: 0.65,
        3: 0.77,
        4: 0.90,
    },
    3: {  # SSR
        0: 0.60,
        1: 0.70,
        2: 0.80,
        3: 0.90,
        4: 1.00,
    },
}

# Full stat effects supplied by an MLB SSR card.
# Lower rarities and limit breaks scale these values using the table above.
MLB_SSR_SUPPORT_EFFECTS = {
    "speed": {
        "speed": 600,
        "power": 300,
    },
    "stamina": {
        "stamina": 550,
        "guts": 250,
    },
    "power": {
        "power": 600,
        "stamina": 350,
    },
    "guts": {
        "guts": 500,
        "speed": 200,
        "power": 200,
    },
    "wit": {
        "wit": 500,
        "speed": 200,
    },
    "group": {
        "speed": 150,
        "stamina": 150,
        "power": 150,
        "guts": 150,
        "wit": 150,
    },
}


# =========================================================
# MOODS AND PAL SUPPORTS
# =========================================================

MOOD_STAT_MODIFIERS = {
    "awful": -0.04,
    "bad": -0.02,
    "normal": 0.00,
    "good": 0.02,
    "great": 0.04,
}

BASE_MOOD_WEIGHTS = {
    "awful": 10.0,
    "bad": 20.0,
    "normal": 40.0,
    "good": 20.0,
    "great": 10.0,
}

# Distribution reached by one MLB SSR Pal card.
MLB_SSR_PAL_MOOD_WEIGHTS = {
    "awful": 0.0,
    "bad": 3.0,
    "normal": 42.0,
    "good": 35.0,
    "great": 20.0,
}


# =========================================================
# APTITUDE EFFECTS
# =========================================================

# Character-card aptitude array:
# 0 Turf, 1 Dirt, 2 Sprint, 3 Mile, 4 Medium, 5 Long.
# Indices 6-9 are intentionally ignored by this game.
APTITUDE_INDEXES = {
    "turf": 0,
    "dirt": 1,
    "sprint": 2,
    "mile": 3,
    "medium": 4,
    "long": 5,
}

SURFACE_APTITUDE_MODIFIERS = {
    "S": 0.05,
    "A": 0.00,
    "B": -0.10,
    "C": -0.20,
    "D": -0.30,
    "E": -0.50,
    "F": -0.70,
    "G": -0.90,
}

DISTANCE_APTITUDE_MODIFIERS = {
    "S": 0.05,
    "A": 0.00,
    "B": -0.10,
    "C": -0.20,
    "D": -0.40,
    "E": -0.60,
    "F": -0.80,
    "G": -0.90,
}

SURFACE_APTITUDE_TARGET_STAT = {"power", "guts"}

DISTANCE_APTITUDE_TARGET_STAT = "speed"


# =========================================================
# RACE CONDITIONS
# =========================================================

RACE_ACTION_TIME_LIMIT_SECONDS = 30

MIN_RACE_DISTANCE = 1000

MAX_RACE_DISTANCE = 3600

RACE_DISTANCE_STEP = 100

DISTANCE_CATEGORIES = {
    "sprint": {
        "minimum": 1000,
        "maximum": 1400,
    },
    "mile": {
        "minimum": 1500,
        "maximum": 1800,
    },
    "medium": {
        "minimum": 1900,
        "maximum": 2400,
    },
    "long": {
        "minimum": 2500,
        "maximum": 3600,
    },
}

# Race selection is based on actual race distances, rather than broad
# Sprint/Mile/Medium/Long category percentages.
#
# These weights were built from the supplied Japanese race calendar:
# G1 = 12, G2 = 5, G3 = 2, Listed = 1, Open = 1.
#
# The surface chance is derived automatically from the totals below.
RACE_DISTANCE_WEIGHTS = {
    "turf": {
        1000: 3,
        1200: 61,
        1400: 44,
        1600: 154,
        1800: 65,
        2000: 117,
        2100: 1,
        2200: 50,
        2400: 57,
        2500: 27,
        2600: 3,
        3000: 18,
        3200: 12,
        3400: 2,
        3600: 5,
    },
    "dirt": {
        1200: 10,
        1400: 14,
        1600: 19,
        1700: 8,
        1800: 32,
        1900: 5,
        2000: 3,
        2100: 2,
    },
}

# Every race selects zero, one, or two random stats.
RACE_BONUS_STAT_COUNT_WEIGHTS = {
    0: 25,
    1: 50,
    2: 25,
}

RACE_BONUS_STAT_THRESHOLD = 300

RACE_BONUS_SPEED_PERCENT_PER_THRESHOLD = 0.025


# =========================================================
# WIT AND STARTS
# =========================================================

# Action failure chance = min(1, 90 / Wit).
WIT_FAILURE_NUMERATOR = 90.0

MIN_WIT_ACTION_FAILURE_CHANCE = 0.0

MAX_WIT_ACTION_FAILURE_CHANCE = 1.0

# Late Start chance = min(35%, 45 / Wit).
LATE_START_NUMERATOR = 45.0

MAX_LATE_START_CHANCE = 0.35

LATE_START_SPEED_MULTIPLIER = 0.50

# Compatibility alias used by older code.
LATE_START_FIRST_TURN_SPEED_MULTIPLIER = LATE_START_SPEED_MULTIPLIER


# =========================================================
# SPEED AND MOVEMENT
# =========================================================

SPEED_ROLL_MINIMUM_MULTIPLIER = 0.85

SPEED_ROLL_MAXIMUM_MULTIPLIER = 1.00

DISTANCE_TRAVEL_DIVISOR = 10.0


# =========================================================
# STAMINA AND EXHAUSTION
# =========================================================

TRAVEL_STAMINA_BASE_COST_PER_METER = 0.2
TRAVEL_STAMINA_DISTANCE_SCALING = 0.0001
TRAVEL_STAMINA_DISTANCE_SCALING_START_METERS = 1000

DIRT_STAMINA_EQUIVALENT_DISTANCE_BONUS = 950


# Action and interaction costs.
PUSH_ATTEMPT_STAMINA_COST = 35.0

HIT_STAMINA_COST = 55.0

POWER_CLASH_LOSER_STAMINA_COST = 75.0

GUTS_DEFENSE_STAMINA_COST = 20.0

DUEL_STAMINA_COST = 15.0


EXHAUSTED_SPEED_MULTIPLIER = 0.25

EXHAUSTED_CAN_PUSH = False


# =========================================================
# PUSHING
# =========================================================

PUSH_RANGE_METERS = 50.0

PUSH_ALLOWED_ON_FIRST_TURN = False

MAX_PUSH_ACTIONS_PER_TEAM_PER_TURN = 1

# A successful Push advances the winner using effective Power.
PUSH_MOVEMENT_POWER_DIVISOR = 20.0

# Distance determines whether a Push that passed its Wit check connects.
# The first matching maximum distance is used.
PUSH_DISTANCE_CONNECTION_CHANCES = (
    (10.0, 0.95),
    (20.0, 0.85),
    (30.0, 0.75),
    (40.0, 0.65),
    (50.0, 0.55),
)

# Push severity thresholds apply to the formula-derived clash margin below.
PUSH_CLEAR_MARGIN_RATIO = 1.15
PUSH_DOMINANT_MARGIN_RATIO = 1.35
PUSH_OVERWHELMING_MARGIN_RATIO = 1.60

# Push impact is intentionally separate from deciding the clash winner.  The
# winner remains Power-vs-Guts (or Power-vs-Power) weighted by the two stats.
# Its impact uses a continuous formula instead of a fixed outcome table:
#
# (winner_stat / loser_stat) ** PUSH_MARGIN_STAT_INFLUENCE_EXPONENT
#     * (1 + PUSH_MARGIN_INTENSITY_SCALE * Beta(alpha, beta))
#
# The shallow stat exponent preserves the stat advantage while making unlikely
# upsets capable of being memorable.  The right-skewed Beta roll keeps most
# clashes ordinary, while still allowing a genuine high-impact tail.
PUSH_MARGIN_STAT_INFLUENCE_EXPONENT = 0.20
PUSH_MARGIN_INTENSITY_ALPHA = 0.70
PUSH_MARGIN_INTENSITY_BETA = 1.70
PUSH_MARGIN_INTENSITY_SCALE = 0.77

# Power vs Guts: when the attacker wins, the defender still gets their
# selected action unless the result is overwhelming. Run movement is reduced
# by the multiplier below. Recover is unaffected by the movement multiplier.
POWER_VS_GUTS_DEFENDER_MOVEMENT_MULTIPLIERS = {
    "narrow": 0.85,
    "clear": 0.65,
    "dominant": 0.35,
    "overwhelming": 0.00,
}

POWER_VS_GUTS_DEFENDER_EXTRA_STAMINA = {
    "narrow": 25.0,
    "clear": 50.0,
    "dominant": 75.0,
    "overwhelming": 100.0,
}

POWER_VS_GUTS_DEFENDER_RUSHED_CHANCES = {
    "narrow": 0.10,
    "clear": 0.25,
    "dominant": 0.50,
    "overwhelming": 1.00,
}

# If Guts wins, the failed Pusher is punished increasingly by the margin.
POWER_VS_GUTS_ATTACKER_EXTRA_STAMINA = {
    "narrow": 0.0,
    "clear": 40.0,
    "dominant": 80.0,
    "overwhelming": 120.0,
}

POWER_VS_GUTS_ATTACKER_RUSHED_CHANCES = {
    "narrow": 0.00,
    "clear": 0.15,
    "dominant": 0.50,
    "overwhelming": 1.00,
}

# An overwhelming loss by the Pusher stuns them on their next turn.
POWER_VS_GUTS_ATTACKER_OVERWHELMING_STUN_TURNS = 1

# Power vs Power is intentionally more punishing because both trainees
# sacrifice their normal movement to initiate the clash.
POWER_VS_POWER_LOSER_EXTRA_STAMINA = {
    "narrow": 50.0,
    "clear": 100.0,
    "dominant": 150.0,
    "overwhelming": 200.0,
}

POWER_VS_POWER_LOSER_RUSHED_CHANCES = {
    "narrow": 0.10,
    "clear": 0.35,
    "dominant": 0.70,
    "overwhelming": 1.00,
}

# An overwhelming Power-clash loss stuns the loser on their next turn.
POWER_VS_POWER_OVERWHELMING_STUN_TURNS = 1

# If one Pusher connects while the opposing Pusher fails their attempt,
# resolve the successful hit as this severity.
UNOPPOSED_POWER_VS_POWER_SEVERITY = "dominant"

# A successful Push against a defender who cannot activate passive Guts
# resolves at this fixed severity rather than treating Guts as zero.
UNDEFENDED_POWER_VS_GUTS_SEVERITY = "dominant"

# =========================================================
# DUELING
# =========================================================

DUEL_RANGE_METERS = 100.0

DUEL_START_RACE_FRACTION = 0.75

DUEL_POWER_DISTANCE_DIVISOR = 20.0


# =========================================================
# RUSHED STATUS
# =========================================================

RUSHED_SPEED_MULTIPLIER = 1.05

RUSHED_STAMINA_MULTIPLIER = 1.60

RUSHED_MINIMUM_TURNS = 1

RUSHED_MAXIMUM_TURNS = 3

# Provisional balance values.
RUSHED_BASE_CHANCE = 0.12

# At 1,200 Guts this removes ten percentage points.
RUSHED_MAX_GUTS_PROTECTION = 0.10

RUSHED_COLLISION_CHANCE_BONUS = 0.12

RUSHED_MAXIMUM_CHANCE = 0.50


# =========================================================
# DAILY REWARDS
# =========================================================

# Integer weights out of 100,000 avoid floating-point drift.
DAILY_REWARD_WEIGHTS = {
    "common": 56000,
    "uncommon": 26474,
    "rare": 10288,
    "epic": 4857,
    "legendary": 2221,
    "mythical": 160,
}

DAILY_REWARD_TOTAL_WEIGHT = 100000

# Fishing uses the same six reward tiers as the old daily reward system,
# but the square landed on selects a different set of rarity weights.
# Every table totals 100,000 for easy balancing.

FISHING_RARITY_WEIGHTS = {
    "black": {
        "common": 74000,
        "uncommon": 18000,
        "rare": 5000,
        "epic": 2000,
        "legendary": 1000,
        "mythical": 0,
    },
    "red": {
        "common": 56000,
        "uncommon": 26474,
        "rare": 10288,
        "epic": 4857,
        "legendary": 2221,
        "mythical": 160,
    },
    "yellow": {
        "common": 50140,
        "uncommon": 28500,
        "rare": 12000,
        "epic": 6000,
        "legendary": 3200,
        "mythical": 160,
    },
    "green": {
        "common": 0,
        "uncommon": 52000,
        "rare": 27000,
        "epic": 13000,
        "legendary": 7360,
        "mythical": 640,
    },
    "blue": {
        "common": 0,
        "uncommon": 0,
        "rare": 50000,
        "epic": 28000,
        "legendary": 19440,
        "mythical": 2560,
    },
}

DAILY_REWARDS = {
    "common": {
        "carats": 75,
    },
    "uncommon": {
        "trainee_single_tickets": 1,
        "support_single_tickets": 1,
    },
    "rare": {
        "trainee_single_tickets": 10,
        "support_single_tickets": 10,
    },
    "epic": {
        "enhanced_trainee_pulls": 10,
        "enhanced_support_pulls": 10,
    },
    "legendary": {
        "ssr_uncap_crystals": 1,
        "sr_uncap_crystals": 2,
        "three_star_selector_tickets": 1,
    },
    "mythical": {"three_star_selector_tickets": 2, "ssr_selector_tickets": 4},
}

# Epic pulls exclude the lowest rarity and use these adjusted weights.
EPIC_PULL_RARITY_WEIGHTS = {
    1: 0,
    2: 79,
    3: 21,
}

MYTHICAL_EXCUSE_DURATION_DAYS = 30


# =========================================================
# WEEKLY QUOTA ECONOMY
# =========================================================

QUOTA_NEUTRAL_PERCENTAGE = 90.0

# 150% quota gives 375 carats:
# (150 - 90) * 6.25 = 375.
QUOTA_REWARD_CARATS_PER_PERCENT_ABOVE_90 = 12.5

# Provisional loss scaling below 90%.
QUOTA_PENALTY_CARATS_PER_PERCENT_BELOW_90 = 12.5

EXCUSED_PLAYERS_CAN_RECEIVE_QUOTA_PENALTIES = False

EXCUSED_PLAYERS_CAN_RECEIVE_QUOTA_REWARDS = True

# =========================================================
# MONTHLY CLUB-RANK REWARDS
# =========================================================

MONTHLY_CLUB_RANK_REWARDS = {
    "SS": 9000,
    "S+": 7200,
    "S": 6300,
    "A+": 5400,
    "A": 4500,
    "B+": 3600,
    "B": 2700,
    "C+": 1800,
    "C": 900,
    "D+": 450,
}


# =========================================================
# MONTHLY AWARD REWARDS
# =========================================================

MONTHLY_PODIUM_REWARDS = {
    "winner": 6600,
    "runner_up": 4800,
    "third": 3200,
}

MONTHLY_SPECIAL_AWARD_REWARD = 6600

MONTHLY_SPECIAL_AWARDS = (
    "FMVP",
    "ROM",
    "MIP",
    "CPOM",
    "POM",
)


# =========================================================
# WEEKLY ECONOMY
# =========================================================

WEEKLY_QUOTA_REWARD_START_PERCENTAGE = 90.0

WEEKLY_QUOTA_POSITIVE_RATE = 12.5

WEEKLY_QUOTA_PENALTY_RATE = 12.5

WEEKLY_PLACEMENT_REWARDS = {
    1: 3600,
    2: 2500,
    3: 2000,
}


# =========================================================
# DAILY LEGEND RACES
# =========================================================

DAILY_LEGEND_ATTEMPTS_PER_DAY = 3

DAILY_LEGEND_CLEAR_CARATS = 600
DAILY_LEGEND_CLEAR_STAR_PIECES = 10

LEGEND_MATCHUP_FIRST_CLEAR_CARATS = 900
LEGEND_MATCHUP_FIRST_CLEAR_STAR_PIECES = 15

# Normal difficulty is used for ordinary Daily Legend challenges.
# Secret difficulty is used for hidden-title matchups and Raid Practice fillers.
DAILY_LEGEND_NORMAL_STAT_MULTIPLIER = 10.0
DAILY_LEGEND_SECRET_STAT_MULTIPLIER = 12.0
RAID_PRACTICE_LEGEND_STAT_MULTIPLIER = (
    DAILY_LEGEND_SECRET_STAT_MULTIPLIER
)


# =========================================================
# VALIDATION
# =========================================================


def _validate_weight_total(
    errors,
    name,
    weights,
    expected_total,
):
    actual_total = sum(weights.values())
    if actual_total != expected_total:
        errors.append(
            f"{name} must total {expected_total}, but currently totals {actual_total}."
        )


def validate_game_config():
    errors = []
    _validate_weight_total(
        errors,
        "DAILY_REWARD_WEIGHTS",
        DAILY_REWARD_WEIGHTS,
        DAILY_REWARD_TOTAL_WEIGHT,
    )
    if set(RACE_DISTANCE_WEIGHTS) != {"turf", "dirt"}:
        errors.append("RACE_DISTANCE_WEIGHTS must define Turf and Dirt.")
    for surface, distance_weights in RACE_DISTANCE_WEIGHTS.items():
        if not distance_weights:
            errors.append(f"{surface.title()} must have at least one race distance.")
            continue
        for distance, weight in distance_weights.items():
            if (
                distance < MIN_RACE_DISTANCE
                or distance > MAX_RACE_DISTANCE
                or distance % RACE_DISTANCE_STEP != 0
            ):
                errors.append(f"{surface.title()} distance {distance}m is invalid.")
            if weight <= 0:
                errors.append(f"{surface.title()} {distance}m must have positive weight.")
    _validate_weight_total(
        errors,
        "RACE_BONUS_STAT_COUNT_WEIGHTS",
        RACE_BONUS_STAT_COUNT_WEIGHTS,
        100,
    )
    if STARTING_CARATS < 0:
        errors.append("STARTING_CARATS cannot be negative.")
    if CARATS_PER_PULL <= 0:
        errors.append("CARATS_PER_PULL must be greater than zero.")
    if TEN_PULL_COST != CARATS_PER_PULL * 10:
        errors.append("TEN_PULL_COST must equal ten single pulls.")
    if TEAM_SIZE != 3:
        errors.append("TEAM_SIZE is expected to be 3.")
    if SUPPORTS_PER_TRAINEE != 6:
        errors.append("SUPPORTS_PER_TRAINEE is expected to be 6.")
    if MAX_STAT <= 0:
        errors.append("MAX_STAT must be greater than zero.")
    if tuple(STAT_NAMES) != (
        "speed",
        "stamina",
        "power",
        "guts",
        "wit",
    ):
        errors.append(
            "STAT_NAMES must contain the five game stats in their expected order."
        )
    expected_lb_values = set(
        range(
            MIN_SUPPORT_LIMIT_BREAK,
            MAX_SUPPORT_LIMIT_BREAK + 1,
        )
    )
    if set(SUPPORT_COPIES_PER_LIMIT_BREAK) != expected_lb_values:
        errors.append(
            "SUPPORT_COPIES_PER_LIMIT_BREAK must define "
            "every limit break from 0 through 4."
        )
    for rarity, table in SUPPORT_STRENGTH_MULTIPLIERS.items():
        if set(table) != expected_lb_values:
            errors.append(
                f"Support rarity {rarity} does not define every limit-break multiplier."
            )
    if SUPPORT_STRENGTH_MULTIPLIERS[1][4] != SUPPORT_STRENGTH_MULTIPLIERS[2][1]:
        errors.append("R 4LB must equal SR 1LB.")
    if SUPPORT_STRENGTH_MULTIPLIERS[2][4] != SUPPORT_STRENGTH_MULTIPLIERS[3][4]:
        errors.append("SR 4LB must equal SSR 4LB.")
    if (
        MIN_RACE_DISTANCE % RACE_DISTANCE_STEP != 0
        or MAX_RACE_DISTANCE % RACE_DISTANCE_STEP != 0
    ):
        errors.append("Race-distance boundaries must match RACE_DISTANCE_STEP.")
    expected_minimum = MIN_RACE_DISTANCE
    for category_name in (
        "sprint",
        "mile",
        "medium",
        "long",
    ):
        category = DISTANCE_CATEGORIES[category_name]
        minimum = category["minimum"]
        maximum = category["maximum"]
        if minimum != expected_minimum:
            errors.append(
                f"{category_name.title()} begins at {minimum}, "
                f"but expected {expected_minimum}."
            )
        if maximum < minimum:
            errors.append(f"{category_name.title()} has an invalid range.")
        if minimum % RACE_DISTANCE_STEP != 0 or maximum % RACE_DISTANCE_STEP != 0:
            errors.append(f"{category_name.title()} does not match RACE_DISTANCE_STEP.")
        expected_minimum = maximum + RACE_DISTANCE_STEP
    if expected_minimum - RACE_DISTANCE_STEP != MAX_RACE_DISTANCE:
        errors.append("Distance categories do not end at MAX_RACE_DISTANCE.")
    if not 0.0 <= MAX_LATE_START_CHANCE <= 1.0:
        errors.append("MAX_LATE_START_CHANCE must be between 0 and 1.")
    if not 0.0 <= RUSHED_BASE_CHANCE <= 1.0:
        errors.append("RUSHED_BASE_CHANCE must be between 0 and 1.")
    if not 0.0 <= RUSHED_MAXIMUM_CHANCE <= 1.0:
        errors.append("RUSHED_MAXIMUM_CHANCE must be between 0 and 1.")
    if errors:
        raise ValueError("\n".join(errors))
    return True


if __name__ == "__main__":
    validate_game_config()
    print("Game configuration is valid.")
    print(
        "Daily reward weight total:",
        sum(DAILY_REWARD_WEIGHTS.values()),
    )
