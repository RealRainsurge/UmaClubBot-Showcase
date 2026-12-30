import json
import random
import uuid
from pathlib import Path

from . import database
from .database import database_connection, utc_now_string
from .game_config import DAILY_REWARDS, FISHING_RARITY_WEIGHTS
from .rewards import (
    get_recent_checkpoints_for_viewer,
    grant_rewards,
    initialize_reward_tables,
)

FANS_PER_FISHING_COIN = 800_000
FISHING_COIN_ITEM_KEY = "fishing_coins"
TEST_OUTING_COINS_PER_PERFORMANCE = 10


FALCON_HYPE_LEVELS = {
    "mild": {
        "display_name": "Mild Hype",
        "gauge": "████░░░░░░░░",
        "success_title": "🎤 The Performance Was a Success!",
        "dialogue": (
            "Nice work! The crowd is warming up, and Falco can feel "
            "the excitement growing! ☆"
        ),
        "gif_asset_key": "smart_falcon_mild_hype_gif_url",
    },
    "great": {
        "display_name": "Great Hype 🎤",
        "gauge": "████████░░░░",
        "success_title": "🎤 The Performance Was a Great Success!",
        "dialogue": (
            "Amazing! The whole venue is cheering for us! "
            "This is what a true winning concert feels like! ☆"
        ),
        "gif_asset_key": "smart_falcon_great_hype_gif_url",
    },
    "special": {
        "display_name": "Special Hype! 🎤",
        "gauge": "████████████",
        "success_title": "🎤 The Performance Was a Grand Success! ☆",
        "dialogue": (
            "This is unbelievable! Every fan is shining with us—Falco "
            "will remember this legendary concert forever! ☆"
        ),
        "gif_asset_key": "smart_falcon_special_hype_gif_url",
    },
}


def get_falcon_hype_level(fans_used):
    fans_used = max(0, int(fans_used))

    if fans_used >= 14_400_000:
        hype_key = "special"
    elif fans_used >= 2_400_000:
        hype_key = "great"
    else:
        hype_key = "mild"

    return {
        "key": hype_key,
        **FALCON_HYPE_LEVELS[hype_key],
    }

FISH_DEFINITIONS = {
    "carp": {
        "name": "Carp",
        "rarity": "common",
        "description": (
            "A familiar freshwater fish and a dependable catch. "
            "Director Akikawa's cat certainly will not complain."
        ),
        "image_filename": "carp.png",
    },
    "trout": {
        "name": "Trout",
        "rarity": "uncommon",
        "description": (
            "A lively freshwater fish prized for its clean flavor and "
            "sporting fight on the line."
        ),
        "image_filename": "trout.png",
    },
    "electric_catfish": {
        "name": "Electric Catfish",
        "rarity": "rare",
        "description": (
            "An unusual catfish capable of producing a powerful electric "
            "discharge. Handle this catch with care."
        ),
        "image_filename": "electric_catfish.png",
    },
    "monkfish": {
        "name": "Monkfish",
        "rarity": "epic",
        "description": (
            "A bizarre deep-water predator with an intimidating appearance "
            "and surprisingly valuable meat."
        ),
        "image_filename": "monkfish.png",
    },
    "bluntnose_sixgill_shark": {
        "name": "Bluntnose Sixgill Shark",
        "rarity": "legendary",
        "description": (
            "An ancient deep-sea shark lineage rarely encountered by ordinary "
            "anglers. A truly extraordinary catch."
        ),
        "image_filename": "bluntnose_sixgill_shark.png",
    },
    "kohaku_koi": {
        "name": "Kohaku Koi",
        "rarity": "mythical",
        "description": (
            "A magnificent red-and-white ornamental koi. Its appearance at "
            "the fishing grounds is mysterious enough to invite Tachyon's interest."
        ),
        "image_filename": "kohaku_koi.png",
    },
}


RARITY_TO_FISH = {
    data["rarity"]: fish_key for fish_key, data in FISH_DEFINITIONS.items()
}


SQUARE_EMOJIS = {
    "black": "⬛",
    "red": "🟥",
    "yellow": "🟨",
    "green": "🟩",
    "blue": "🟦",
    "purple": "🟪",
}


def format_fishing_board(board=None):
    colors = list(board) if board is not None else ["black"] * 15
    if len(colors) != 15:
        raise ValueError("Fishing boards must contain exactly 15 squares.")
    # WORD JOINER is invisible, preserves the no-space appearance, and stops
    # Discord from wrapping trailing squares onto a stray second line.
    return "\u2060".join(SQUARE_EMOJIS[color] for color in colors)


def initialize_outing_tables() -> None:
    initialize_reward_tables()
    if database.DATABASE_ENGINE == "postgresql":
        return
    with database_connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS outing_fan_exchange (
                user_id INTEGER NOT NULL,
                checkpoint_id TEXT NOT NULL,
                checkpoint_date TEXT NOT NULL,
                redeemed_fans INTEGER NOT NULL DEFAULT 0
                    CHECK (redeemed_fans >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, checkpoint_id),
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS fish_inventory (
                user_id INTEGER NOT NULL,
                fish_key TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 0
                    CHECK (quantity >= 0),
                lifetime_caught INTEGER NOT NULL DEFAULT 0
                    CHECK (lifetime_caught >= 0),
                first_caught_at TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, fish_key),
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS fishing_stats (
                user_id INTEGER PRIMARY KEY,
                total_fish_caught INTEGER NOT NULL DEFAULT 0
                    CHECK (total_fish_caught >= 0),
                perfect_casts INTEGER NOT NULL DEFAULT 0
                    CHECK (perfect_casts >= 0),
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS fishing_sessions (
                session_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                coin_cost INTEGER NOT NULL
                    CHECK (coin_cost IN (1, 2)),
                board_json TEXT NOT NULL,
                status TEXT NOT NULL
                    CHECK (status IN ('pending', 'completed', 'cancelled')),
                selected_spot INTEGER,
                square_color TEXT,
                fish_key TEXT,
                created_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            );

            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_one_pending_fishing_session_per_user
            ON fishing_sessions(user_id)
            WHERE status = 'pending';
            """)


def _ensure_item_row(connection, user_id: int, item_key: str, now: str) -> None:
    connection.execute(
        """
        INSERT INTO items (
            user_id,
            item_key,
            quantity,
            updated_at
        )
        VALUES (?, ?, 0, ?)
        ON CONFLICT (user_id, item_key)
        DO NOTHING
        """,
        (int(user_id), str(item_key), now),
    )


def get_fishing_coin_count(user_id: int) -> int:
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE user_id = ? AND item_key = ?
            """,
            (int(user_id), FISHING_COIN_ITEM_KEY),
        ).fetchone()
    return int(row["quantity"]) if row is not None else 0


def _get_linked_viewer_id(connection, user_id: int) -> str:
    player = connection.execute(
        """
        SELECT club_viewer_id
        FROM players
        WHERE user_id = ?
        """,
        (int(user_id),),
    ).fetchone()
    if player is None:
        raise ValueError("You do not have a game account yet.")
    viewer_id = player["club_viewer_id"]
    if viewer_id is None or not str(viewer_id).strip():
        raise ValueError("Your game account is not linked to a club identity.")
    return str(viewer_id)


def _lock_outing_account(connection, user_id):
    """Serialize mutations for one account before reading its consumable state."""
    if database.DATABASE_ENGINE == "postgresql":
        row = connection.execute(
            "SELECT user_id FROM players WHERE user_id = ? FOR UPDATE", (user_id,)
        ).fetchone()
    else:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT user_id FROM players WHERE user_id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise ValueError("You do not have a game account yet.")


def _load_performance_checkpoints(user_id):
    with database_connection() as connection:
        viewer_id = _get_linked_viewer_id(connection, user_id)
    checkpoints = get_recent_checkpoints_for_viewer(viewer_id, limit=2)
    if not checkpoints:
        raise ValueError(
            "No valid live fan checkpoint was found for your linked club identity."
        )
    return viewer_id, checkpoints


def get_performance_status(user_id: int, test_mode: bool = False) -> dict:
    user_id = int(user_id)

    if test_mode:
        return {
            "test_mode": True,
            "checkpoint": None,
            "checkpoints": [],
            "today_fans": None,
            "yesterday_fans": None,
            "redeemed_fans": None,
            "available_fans": None,
            "coins_available": TEST_OUTING_COINS_PER_PERFORMANCE,
        }

    _viewer_id, checkpoints = _load_performance_checkpoints(user_id)
    with database_connection() as connection:
        return _performance_status(connection, user_id, checkpoints)


def _performance_status(connection, user_id, checkpoints):
    entries = []
    for checkpoint in checkpoints:
        row = connection.execute(
            """
            SELECT redeemed_fans
            FROM outing_fan_exchange
            WHERE user_id = ? AND checkpoint_id = ?
            """,
            (user_id, str(checkpoint["checkpoint_id"])),
        ).fetchone()
        redeemed_fans = int(row["redeemed_fans"]) if row else 0
        fan_gain = max(0, int(checkpoint["fan_gain"]))
        entries.append({
            **checkpoint,
            "redeemed_fans": redeemed_fans,
            "available_fans": max(0, fan_gain - redeemed_fans),
        })

    today = entries[-1]
    yesterday = entries[-2] if len(entries) > 1 else None
    available_fans = sum(entry["available_fans"] for entry in entries)

    return {
        "test_mode": False,
        "checkpoint": today,
        "checkpoints": entries,
        "today_fans": today["fan_gain"],
        "yesterday_fans": yesterday["fan_gain"] if yesterday else 0,
        "redeemed_fans": sum(
            entry["redeemed_fans"] for entry in entries
        ),
        "available_fans": available_fans,
        "coins_available": available_fans // FANS_PER_FISHING_COIN,
    }


def claim_fishing_coins(user_id: int, test_mode: bool = False) -> dict:
    initialize_outing_tables()
    user_id = int(user_id)
    now = utc_now_string()
    if test_mode:
        coins = TEST_OUTING_COINS_PER_PERFORMANCE
        with database_connection() as connection:
            _lock_outing_account(connection, user_id)
            _ensure_item_row(connection, user_id, FISHING_COIN_ITEM_KEY, now)
            connection.execute(
                """
                UPDATE items
                SET quantity = quantity + ?, updated_at = ?
                WHERE user_id = ? AND item_key = ?
                """,
                (coins, now, user_id, FISHING_COIN_ITEM_KEY),
            )
        return {
            "coins_awarded": coins,
            "fans_redeemed": coins * FANS_PER_FISHING_COIN,
            "test_mode": True,
        }
    viewer_id, checkpoints = _load_performance_checkpoints(user_id)
    with database_connection() as connection:
        _lock_outing_account(connection, user_id)
        if _get_linked_viewer_id(connection, user_id) != viewer_id:
            raise ValueError("Your linked club identity changed. Please reopen the outing.")
        status = _performance_status(connection, user_id, checkpoints)
        coins = int(status["coins_available"])
        if coins <= 0:
            raise ValueError(
                "Smart Falcon says the crowd has not grown enough for another "
                "performance yet. You need "
                f"{FANS_PER_FISHING_COIN:,} unredeemed fans per Fishing Coin."
            )
        fans_redeemed = coins * FANS_PER_FISHING_COIN
        remaining_fans = fans_redeemed
        _ensure_item_row(connection, user_id, FISHING_COIN_ITEM_KEY, now)
        for checkpoint in status["checkpoints"]:
            available_fans = int(checkpoint["available_fans"])
            redeemed_here = min(available_fans, remaining_fans)
            if redeemed_here <= 0:
                continue
            connection.execute(
                """
                INSERT INTO outing_fan_exchange (
                    user_id,
                    checkpoint_id,
                    checkpoint_date,
                    redeemed_fans,
                    source_club_id,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (user_id, checkpoint_id)
                DO UPDATE SET
                    redeemed_fans = outing_fan_exchange.redeemed_fans
                        + excluded.redeemed_fans,
                    updated_at = excluded.updated_at
                """,
                (
                    user_id,
                    str(checkpoint["checkpoint_id"]),
                    str(checkpoint["checkpoint_date"]),
                    redeemed_here,
                    int(checkpoint["club_id"]),
                    now,
                ),
            )
            remaining_fans -= redeemed_here
        if remaining_fans != 0:
            raise RuntimeError(
                "Fishing Coin redemption could not allocate the available fans."
            )
        connection.execute(
            """
            UPDATE items
            SET quantity = quantity + ?, updated_at = ?
            WHERE user_id = ? AND item_key = ?
            """,
            (coins, now, user_id, FISHING_COIN_ITEM_KEY),
        )
    return {
        "coins_awarded": coins,
        "fans_redeemed": fans_redeemed,
        "test_mode": False,
        "checkpoints": status["checkpoints"],
    }


def _build_fishing_board(coin_cost: int) -> list[str]:
    board = ["black"] * 15
    if int(coin_cost) == 1:
        center_color = "green"
        pattern = {
            -2: "red",
            -1: "yellow",
            0: "green",
            1: "yellow",
            2: "red",
        }
    else:
        center_color = "blue"
        pattern = {
            -3: "red",
            -2: "yellow",
            -1: "green",
            0: "blue",
            1: "green",
            2: "yellow",
            3: "red",
        }
    center_index = random.randrange(15)
    for offset, color in pattern.items():
        index = center_index + offset
        if 0 <= index < 15:
            board[index] = color
    if board[center_index] != center_color:
        board[center_index] = center_color
    return board


def _pending_fishing_session(connection, user_id):
    row = connection.execute(
        """
        SELECT * FROM fishing_sessions
        WHERE user_id = ? AND status = 'pending'
        ORDER BY created_at DESC LIMIT 1
        """,
        (int(user_id),),
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["board"] = json.loads(result.pop("board_json"))
    return result


def get_pending_fishing_session(user_id: int) -> dict | None:
    with database_connection() as connection:
        return _pending_fishing_session(connection, user_id)


def start_fishing_session(user_id: int, coin_cost: int) -> dict:
    initialize_outing_tables()
    user_id = int(user_id)
    coin_cost = int(coin_cost)
    if coin_cost not in (1, 2):
        raise ValueError("Fishing trips cost either 1 or 2 Fishing Coins.")
    now = utc_now_string()
    board = _build_fishing_board(coin_cost)
    session_id = str(uuid.uuid4())
    with database_connection() as connection:
        _lock_outing_account(connection, user_id)
        pending = _pending_fishing_session(connection, user_id)
        if pending is not None:
            return pending
        _ensure_item_row(connection, user_id, FISHING_COIN_ITEM_KEY, now)
        row = connection.execute(
            """
            SELECT quantity
            FROM items
            WHERE user_id = ? AND item_key = ?
            """,
            (user_id, FISHING_COIN_ITEM_KEY),
        ).fetchone()
        balance = int(row["quantity"]) if row is not None else 0
        if balance < coin_cost:
            raise ValueError("You do not have enough Fishing Coins for that trip.")
        connection.execute(
            """
            UPDATE items
            SET quantity = quantity - ?, updated_at = ?
            WHERE user_id = ? AND item_key = ?
            """,
            (coin_cost, now, user_id, FISHING_COIN_ITEM_KEY),
        )
        connection.execute(
            """
            INSERT INTO fishing_sessions (
                session_id,
                user_id,
                coin_cost,
                board_json,
                status,
                created_at
            )
            VALUES (?, ?, ?, ?, 'pending', ?)
            """,
            (session_id, user_id, coin_cost, json.dumps(board), now),
        )
    return {
        "session_id": session_id,
        "user_id": user_id,
        "coin_cost": coin_cost,
        "board": board,
        "status": "pending",
        "created_at": now,
    }


def _roll_rarity(square_color: str) -> str:
    weights = FISHING_RARITY_WEIGHTS[str(square_color)]
    total = sum(int(value) for value in weights.values())
    roll = random.randint(1, total)
    cumulative = 0
    for rarity, weight in weights.items():
        cumulative += int(weight)
        if roll <= cumulative:
            return rarity
    raise RuntimeError("Fishing rarity weights are invalid.")


def resolve_fishing_session(user_id: int, selected_spot: int, *, session_id: str | None = None) -> dict:
    initialize_outing_tables()
    user_id = int(user_id)
    selected_spot = int(selected_spot)
    if selected_spot < 1 or selected_spot > 15:
        raise ValueError("Choose a fishing spot from 1 to 15.")
    now = utc_now_string()
    with database_connection() as connection:
        _lock_outing_account(connection, user_id)
        row = connection.execute(
            """
            SELECT *
            FROM fishing_sessions
            WHERE user_id = ? AND status = 'pending'
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise ValueError("You do not have an active fishing trip.")
        if session_id is not None and str(row["session_id"]) != str(session_id):
            raise ValueError("This fishing board is no longer active. Reopen your current trip.")
        board = json.loads(row["board_json"])
        square_color = str(board[selected_spot - 1])
        rarity = _roll_rarity(square_color)
        fish_key = RARITY_TO_FISH[rarity]
        fish_data = FISH_DEFINITIONS[fish_key]
        perfect_color = "green" if int(row["coin_cost"]) == 1 else "blue"
        perfect_cast = square_color == perfect_color
        fish_row = connection.execute(
            """
            SELECT quantity, lifetime_caught
            FROM fish_inventory
            WHERE user_id = ? AND fish_key = ?
            """,
            (user_id, fish_key),
        ).fetchone()
        if fish_row is None:
            connection.execute(
                """
                INSERT INTO fish_inventory (
                    user_id,
                    fish_key,
                    quantity,
                    lifetime_caught,
                    first_caught_at,
                    updated_at
                )
                VALUES (?, ?, 1, 1, ?, ?)
                """,
                (user_id, fish_key, now, now),
            )
        else:
            connection.execute(
                """
                UPDATE fish_inventory
                SET
                    quantity = quantity + 1,
                    lifetime_caught = lifetime_caught + 1,
                    updated_at = ?
                WHERE user_id = ? AND fish_key = ?
                """,
                (now, user_id, fish_key),
            )
        connection.execute(
            """
            INSERT INTO fishing_stats (
                user_id,
                total_fish_caught,
                perfect_casts,
                updated_at
            )
            VALUES (?, 1, ?, ?)
            ON CONFLICT (user_id)
            DO UPDATE SET
                -- PostgreSQL exposes both the stored target row and the
                -- incoming EXCLUDED row inside an upsert. Qualify the
                -- stored values so its parser does not treat these counters
                -- as ambiguous. SQLite accepts the same qualified form.
                total_fish_caught = fishing_stats.total_fish_caught + 1,
                perfect_casts = fishing_stats.perfect_casts
                    + excluded.perfect_casts,
                updated_at = excluded.updated_at
            """,
            (user_id, 1 if perfect_cast else 0, now),
        )
        connection.execute(
            """
            UPDATE fishing_sessions
            SET
                status = 'completed',
                selected_spot = ?,
                square_color = ?,
                fish_key = ?,
                completed_at = ?
            WHERE session_id = ?
            """,
            (
                selected_spot,
                square_color,
                fish_key,
                now,
                row["session_id"],
            ),
        )
    return {
        "session_id": row["session_id"],
        "coin_cost": int(row["coin_cost"]),
        "board": board,
        "selected_spot": selected_spot,
        "square_color": square_color,
        "rarity": rarity,
        "fish_key": fish_key,
        "fish": dict(fish_data),
        "perfect_cast": perfect_cast,
    }


def get_fish_inventory(user_id: int, include_zero: bool = False) -> list[dict]:
    where_quantity = "" if include_zero else "AND quantity > 0"
    with database_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT fish_key, quantity, lifetime_caught, first_caught_at, updated_at
            FROM fish_inventory
            WHERE user_id = ? {where_quantity}
            ORDER BY lifetime_caught DESC, fish_key ASC
            """,
            (int(user_id),),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item.update(FISH_DEFINITIONS.get(item["fish_key"], {}))
        result.append(item)
    return result


def _read_fishing_stats(user_id: int, *, include_owned: bool = False) -> dict:
    user_id = int(user_id)
    # Scalar subqueries return a row even when the account has never fished.
    # All outing totals come from one read-only statement on a migrated schema.
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT
                COALESCE((SELECT total_fish_caught FROM fishing_stats WHERE user_id = ?), 0)
                    AS total_fish_caught,
                COALESCE((SELECT perfect_casts FROM fishing_stats WHERE user_id = ?), 0)
                    AS perfect_casts,
                COALESCE((SELECT lifetime_caught FROM fish_inventory
                          WHERE user_id = ? AND fish_key = 'kohaku_koi'), 0)
                    AS kohaku_koi_caught,
                COALESCE((SELECT quantity FROM items
                          WHERE user_id = ? AND item_key = ?), 0)
                    AS fishing_coins,
                COALESCE((SELECT SUM(quantity) FROM fish_inventory
                          WHERE user_id = ? AND quantity > 0), 0)
                    AS fish_owned
            """,
            (user_id, user_id, user_id, user_id, FISHING_COIN_ITEM_KEY, user_id),
        ).fetchone()
    stats = {key: int(row[key]) for key in (
        "total_fish_caught", "perfect_casts", "kohaku_koi_caught", "fishing_coins"
    )}
    if include_owned:
        stats["fish_owned"] = int(row["fish_owned"])
    return stats


def get_fishing_stats(user_id: int) -> dict:
    return _read_fishing_stats(user_id)


def get_outing_summary(user_id: int) -> dict:
    return _read_fishing_stats(user_id, include_owned=True)


def get_fish_entry(user_id: int, fish_key: str) -> dict:
    fish_key = str(fish_key)
    if fish_key not in FISH_DEFINITIONS:
        raise ValueError("Unknown fish.")
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT quantity, lifetime_caught, first_caught_at
            FROM fish_inventory
            WHERE user_id = ? AND fish_key = ?
            """,
            (int(user_id), fish_key),
        ).fetchone()
    result = {
        "fish_key": fish_key,
        **FISH_DEFINITIONS[fish_key],
        "quantity": int(row["quantity"]) if row else 0,
        "lifetime_caught": int(row["lifetime_caught"]) if row else 0,
        "first_caught_at": row["first_caught_at"] if row else None,
    }
    result["discovered"] = result["lifetime_caught"] > 0
    result["reward"] = dict(DAILY_REWARDS[result["rarity"]])
    return result


def _multiply_rewards(rewards: dict, quantity: int) -> dict:
    return {key: int(value) * int(quantity) for key, value in rewards.items()}


def sell_fish(user_id: int, fish_key: str, quantity: int) -> dict:
    initialize_outing_tables()
    user_id = int(user_id)
    fish_key = str(fish_key)
    quantity = int(quantity)
    if fish_key not in FISH_DEFINITIONS:
        raise ValueError("Unknown fish.")
    if quantity <= 0:
        raise ValueError("You must sell at least one fish.")
    fish = FISH_DEFINITIONS[fish_key]
    rewards = _multiply_rewards(DAILY_REWARDS[fish["rarity"]], quantity)
    now = utc_now_string()
    sale_id = f"fish-sale:{uuid.uuid4()}"
    with database_connection() as connection:
        _lock_outing_account(connection, user_id)
        row = connection.execute(
            """
            SELECT quantity
            FROM fish_inventory
            WHERE user_id = ? AND fish_key = ?
            """,
            (user_id, fish_key),
        ).fetchone()
        owned = int(row["quantity"]) if row else 0
        if owned < quantity:
            raise ValueError(f"You only own {owned:,} {fish['name']}.")
        connection.execute(
            """
            UPDATE fish_inventory
            SET quantity = quantity - ?, updated_at = ?
            WHERE user_id = ? AND fish_key = ?
            """,
            (quantity, now, user_id, fish_key),
        )
        granted = grant_rewards(
            connection=connection,
            user_id=user_id,
            rewards=rewards,
            reason=(
                f"Sold {quantity:,} {fish['name']}"
                + ("" if quantity == 1 else " fish")
                + " to Director Akikawa"
            ),
            reference_type="fish_sale",
            reference_id=sale_id,
            now=now,
        )
        reward_record = {
            "fish_key": fish_key,
            "quantity": quantity,
            "configured_rewards": rewards,
            "granted": granted,
        }
        connection.execute(
            """
            INSERT INTO reward_history (
                reward_id,
                user_id,
                reward_type,
                reward_tier,
                reward_data,
                created_at
            )
            VALUES (?, ?, 'fish_sale', ?, ?, ?)
            """,
            (
                sale_id,
                user_id,
                fish["rarity"],
                json.dumps(reward_record, ensure_ascii=False),
                now,
            ),
        )
    return {
        "fish_key": fish_key,
        "fish": dict(fish),
        "quantity": quantity,
        "rewards": rewards,
        "granted": granted,
        "sale_id": sale_id,
    }


def fish_image_path(project_root: str | Path, fish_key: str) -> Path:
    data = FISH_DEFINITIONS[str(fish_key)]
    return Path(project_root) / "Discord Bot" / "Outing Assets" / data["image_filename"]
