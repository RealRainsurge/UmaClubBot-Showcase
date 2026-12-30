from Game.database import DATABASE_ENGINE, database_connection, utc_now_string
from .carat_balance import lock_carat_balance
from .inventory import apply_item_delta

APTITUDE_ITEM_KEY = "aptitude_enhancement_manual"

BULLET_SHOT_ITEM_KEY = "bullet_shot"
LITTLE_MISS_MONSTER_ITEM_KEY = "little_miss_monster"
ALL_IN_ON_JAPANS_STAGE_ITEM_KEY = "all_in_on_japans_stage"
A_PERFECT_VICTORY_ITEM_KEY = "a_perfect_victory"
TREMENDOUS_MACHINE_ITEM_KEY = "tremendous_machine"
THE_REST_NOWHERE_ITEM_KEY = "the_rest_nowhere"


APTITUDE_ORDER = [
    "G",
    "F",
    "E",
    "D",
    "C",
    "B",
    "A",
    "S",
]


def selectable_aptitude_boosts(aptitudes):
    """Return aptitude keys that an Enhancement Manual can still improve."""
    return [
        key
        for key, grade in dict(aptitudes or {}).items()
        if str(grade or "").upper() in APTITUDE_ORDER[:-1]
    ]


HELD_ITEM_DEFINITIONS = {
    APTITUDE_ITEM_KEY: {
        "name": "Aptitude Enhancement Manual",
        "description": (
            "Raises one selected aptitude of the equipped Umamusume by one tier."
        ),
        "type": "aptitude_boost",
    },
    BULLET_SHOT_ITEM_KEY: {
        "name": "Bullet Shot!",
        "description": (
            "A weakened form of Dicta Striker's unique skill. Its active burst "
            "raises Speed, Power, and Guts by 20% for that Run action, costs "
            "1.5x normal Run stamina, slightly raises Late Start chance, and "
            "slightly raises the chance of being Rushed on turn 1."
        ),
        "type": "raid_unique",
        "skill_id": "bullet_shot_player",
        "tradable": False,
    },
    LITTLE_MISS_MONSTER_ITEM_KEY: {
        "name": "Little Miss ♪ Monster ☆",
        "description": (
            "A weakened form of Haiseiko's passive unique skill. Duels involving "
            "the holder can begin in the final 30% of a race and from up to 150m "
            "away. When a Duel begins, each other active Umamusume within 150m "
            "raises the holder's Power and Guts by 20% for that turn. The holder "
            "does not count herself, and overlapping copies do not stack their "
            "Duel range or activation window."
        ),
        "type": "raid_unique",
        "skill_id": "little_miss_monster_player",
        "tradable": False,
    },
    ALL_IN_ON_JAPANS_STAGE_ITEM_KEY: {
        "name": "All In on Japan's Stage",
        "description": (
            "A strategic passive inherited from Obey Your Master. It has four "
            "player tiers: Medium; Turf Medium; Turf Medium at exactly 2,400m; "
            "and Turf races at exactly 2,400m on Tokyo racetrack. Higher tiers "
            "last longer, "
            "add more Wit to effective Speed, reduce Run stamina costs and Wit "
            "failures, strengthen Power-vs-Guts defense, and make nearby enemies' "
            "Wit checks harder. It can activate successfully only once per race."
        ),
        "type": "raid_unique",
        "skill_id": "all_in_on_japans_stage_player",
        "tradable": False,
    },
    A_PERFECT_VICTORY_ITEM_KEY: {
        "name": "A Perfect Victory!",
        "description": (
            "A weakened form of the unique skill A Perfect Victory! After 55% "
            "of the race, "
            "it can activate while leading or within 400m of the leader. A "
            "successful activation lasts three turns: Run movement rises from "
            "10% to 15% to 20%, Run travel stamina is reduced by 20%, and Guts "
            "is raised by 15%. A failed activation check may be retried while "
            "the conditions still match."
        ),
        "type": "raid_unique",
        "skill_id": "a_perfect_victory_player",
        "tradable": False,
    },
    TREMENDOUS_MACHINE_ITEM_KEY: {
        "name": "Tremendous Machine",
        "description": (
            "Replaces Run with Tremendous Machine. Power contributes 0.5 "
            "percentage points more for each 1% of the race travelled, reaching "
            "50% at the finish instead of using the normal late-race Power rule. "
            "It adds 50 percentage points to Duel win chance, capped at 95%. "
            "While defending with this action, Power-vs-Guts defense is an "
            "automatic dominant win. The active action still uses a normal Wit "
            "check and has no stamina discount."
        ),
        "type": "raid_unique",
        "skill_id": "tremendous_machine_player",
        "tradable": False,
    },
    THE_REST_NOWHERE_ITEM_KEY: {
        "name": "The Rest Nowhere",
    "description": (
        "Carries The Rest Nowhere. From the beginning of the race, opponents "
        "more than 220m behind are marked until they close to within 220m or "
        "pass the holder. Each mark grants 5% Run movement and 5% less Run "
        "travel stamina, capped at 20%. The held-item version does not "
        "penalize marked opponents. Before the final 20%, up to twice per "
        "race, beginning a Run outside first adds 20% of Power to that "
        "Run's movement."
    ),
        "type": "raid_unique",
        "skill_id": "the_rest_nowhere_player",
        "tradable": False,
    },
}


def initialize_held_item_tables():
    if DATABASE_ENGINE == "postgresql":
        return
    with database_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS trainee_held_items (
                user_id INTEGER NOT NULL,
                card_id INTEGER NOT NULL,
                item_key TEXT NOT NULL,
                item_data TEXT,
                equipped_at TEXT NOT NULL,
                slot_number INTEGER NOT NULL DEFAULT 1
                    CHECK (slot_number BETWEEN 1 AND 2),

                PRIMARY KEY (
                    user_id,
                    card_id,
                    slot_number
                )
            )
            """)


def get_held_items(user_id, card_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM trainee_held_items
            WHERE
                user_id = ?
                AND card_id = ?
            ORDER BY slot_number
            """,
            (
                int(user_id),
                int(card_id),
            ),
        ).fetchall()
    return [dict(row) for row in rows]


def get_held_item(user_id, card_id):
    """Compatibility helper for callers that only need the first item."""
    items = get_held_items(user_id, card_id)
    return items[0] if items else None


def equip_held_item(
    user_id,
    card_id,
    item_key,
    item_data=None,
):
    user_id = int(user_id)
    card_id = int(card_id)
    if item_key not in HELD_ITEM_DEFINITIONS:
        raise ValueError("Unknown held item.")
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        if connection.execute(
            "SELECT 1 FROM trainee_inventory WHERE user_id=? AND card_id=?",
            (user_id, card_id),
        ).fetchone() is None:
            raise ValueError("You do not own that trainee.")
        existing = connection.execute(
            """
            SELECT item_key, slot_number
            FROM trainee_held_items
            WHERE
                user_id = ?
                AND card_id = ?
            """,
            (
                user_id,
                card_id,
            ),
        ).fetchall()
        if len(existing) >= 2:
            raise ValueError("This Umamusume already has two held items equipped.")
        used_slots = {int(row["slot_number"]) for row in existing}
        slot_number = 1 if 1 not in used_slots else 2
        if apply_item_delta(connection, user_id, item_key, -1, now) is None:
            raise ValueError("You do not own this item.")
        connection.execute(
            """
            INSERT INTO trainee_held_items (
                user_id,
                card_id,
                item_key,
                item_data,
                equipped_at,
                slot_number
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                card_id,
                item_key,
                item_data,
                now,
                slot_number,
            ),
        )


def unequip_held_item(
    user_id,
    card_id,
    slot_number=None,
):
    user_id = int(user_id)
    card_id = int(card_id)
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        parameters = [user_id, card_id]
        slot_clause = ""
        if slot_number is not None:
            slot_clause = " AND slot_number = ?"
            parameters.append(int(slot_number))
        equipped = connection.execute(
            f"""
            SELECT item_key, slot_number
            FROM trainee_held_items
            WHERE
                user_id = ?
                AND card_id = ?
                {slot_clause}
            ORDER BY slot_number
            LIMIT 1
            """,
            tuple(parameters),
        ).fetchone()
        if equipped is None:
            raise ValueError("This Umamusume has no held item.")
        item_key = equipped["item_key"]
        connection.execute(
            """
            DELETE FROM trainee_held_items
            WHERE user_id = ? AND card_id = ? AND slot_number = ?
            """,
            (
                user_id,
                card_id,
                int(equipped["slot_number"]),
            ),
        )
        apply_item_delta(connection, user_id, item_key, 1, now)


def return_held_item_to_inventory(
    connection,
    user_id,
    card_id,
):
    user_id = int(user_id)
    card_id = int(card_id)
    if lock_carat_balance(connection, user_id) is None:
        raise ValueError("Game account does not exist.")
    equipped = connection.execute(
        """
        SELECT item_key
        FROM trainee_held_items
        WHERE
            user_id = ?
            AND card_id = ?
        """,
        (
            user_id,
            card_id,
        ),
    ).fetchall()
    #
    # The trainee wasn't holding anything.
    #
    if not equipped:
        return []
    item_keys = [str(row["item_key"]) for row in equipped]
    now = utc_now_string()
    #
    # Remove it from the trainee.
    #
    connection.execute(
        """
        DELETE FROM trainee_held_items
        WHERE
            user_id = ?
            AND card_id = ?
        """,
        (
            user_id,
            card_id,
        ),
    )
    #
    # Return every equipped item to inventory.
    for item_key in item_keys:
        apply_item_delta(connection, user_id, item_key, 1, now)
    return item_keys


def apply_held_item_effects(
    user_id,
    card_id,
    aptitudes,
    *, held_items=None,
):
    result = dict(aptitudes)
    if held_items is None:
        held_items = get_held_items(user_id, card_id)
    for held_item in held_items:
        definition = HELD_ITEM_DEFINITIONS.get(held_item["item_key"])
        if definition is None or definition["type"] != "aptitude_boost":
            continue
        aptitude = held_item["item_data"]
        current = result.get(aptitude)
        if current not in APTITUDE_ORDER:
            continue
        index = APTITUDE_ORDER.index(current)
        if index < len(APTITUDE_ORDER) - 1:
            result[aptitude] = APTITUDE_ORDER[index + 1]
    return result


def get_user_held_items(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM trainee_held_items
            WHERE user_id = ?
            ORDER BY card_id, slot_number
            """,
            (int(user_id),),
        ).fetchall()
    return [dict(row) for row in rows]
