import json
import random
from datetime import datetime, timedelta, timezone
from typing import Any
from app_core.time_utils import effective_data_date

from .carat_balance import apply_carat_delta, lock_carat_balance
from .database import database_connection, utc_now_string
from .club_state import load_historical_months
from .enhanced_gacha import grant_epic_daily_pulls
from .inventory import apply_item_delta
from .game_config import (
    DAILY_REWARD_TOTAL_WEIGHT,
    DAILY_REWARD_WEIGHTS,
    DAILY_REWARDS,
)


def _legacy_initialize_reward_tables() -> None:
    """Pre-Phase-1 repair routine retained for explicit recovery only."""
    with database_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS game_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS reward_history (
                reward_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                reward_type TEXT NOT NULL,
                reward_tier TEXT,
                reward_data TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            )
            """)
        reward_history_info = connection.execute("""
            PRAGMA table_info(reward_history)
            """).fetchall()
        reward_history_columns = {row["name"]: row for row in reward_history_info}
        reward_id_row = reward_history_columns.get("reward_id")
        reward_id_type = (
            str(reward_id_row["type"]).upper() if reward_id_row is not None else ""
        )
        needs_reward_history_rebuild = (
            reward_id_type != "TEXT"
            or "reward_tier" not in reward_history_columns
            or "created_at" not in reward_history_columns
        )
        if needs_reward_history_rebuild:
            connection.execute("""
                ALTER TABLE reward_history
                RENAME TO reward_history_old
                """)
            connection.execute("""
                CREATE TABLE reward_history (
                    reward_id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    reward_type TEXT NOT NULL,
                    reward_tier TEXT,
                    reward_data TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id)
                        REFERENCES players(user_id)
                        ON DELETE CASCADE
                )
                """)
            old_columns = {
                row["name"]
                for row in connection.execute("""
                    PRAGMA table_info(reward_history_old)
                    """).fetchall()
            }
            if (
                "reward_id" in old_columns
                and "user_id" in old_columns
                and "reward_type" in old_columns
                and "reward_data" in old_columns
            ):
                reward_tier_expression = (
                    "reward_tier" if "reward_tier" in old_columns else "NULL"
                )
                created_at_expression = (
                    "created_at" if "created_at" in old_columns else "''"
                )
                connection.execute(f"""
                    INSERT OR IGNORE INTO reward_history (
                        reward_id,
                        user_id,
                        reward_type,
                        reward_tier,
                        reward_data,
                        created_at
                    )
                    SELECT
                        CAST(reward_id AS TEXT),
                        user_id,
                        reward_type,
                        {reward_tier_expression},
                        reward_data,
                        {created_at_expression}
                    FROM reward_history_old
                    """)
            connection.execute("""
                DROP TABLE reward_history_old
                """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS daily_claims (
                claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                checkpoint_id TEXT NOT NULL,
                checkpoint_date TEXT NOT NULL,
                fan_gain INTEGER NOT NULL,
                reward_tier TEXT NOT NULL,
                reward_data TEXT NOT NULL,
                claimed_at TEXT NOT NULL,
                UNIQUE (user_id, checkpoint_id),
                FOREIGN KEY (user_id)
                    REFERENCES players(user_id)
                    ON DELETE CASCADE
            )
            """)
        daily_claim_info = connection.execute("""
            PRAGMA table_info(daily_claims)
            """).fetchall()
        daily_claim_columns = {row["name"]: row for row in daily_claim_info}
        expected_daily_columns = {
            "claim_id",
            "user_id",
            "checkpoint_id",
            "checkpoint_date",
            "fan_gain",
            "reward_tier",
            "reward_data",
            "claimed_at",
        }
        needs_daily_claims_rebuild = (
            set(daily_claim_columns.keys()) != expected_daily_columns
        )
        if needs_daily_claims_rebuild:
            connection.execute("""
                ALTER TABLE daily_claims
                RENAME TO daily_claims_old
                """)
            connection.execute("""
                CREATE TABLE daily_claims (
                    claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    checkpoint_id TEXT NOT NULL,
                    checkpoint_date TEXT NOT NULL,
                    fan_gain INTEGER NOT NULL,
                    reward_tier TEXT NOT NULL,
                    reward_data TEXT NOT NULL,
                    claimed_at TEXT NOT NULL,
                    UNIQUE (
                        user_id,
                        checkpoint_id
                    ),
                    FOREIGN KEY (
                        user_id
                    )
                        REFERENCES players(
                            user_id
                        )
                        ON DELETE CASCADE
                )
                """)
            old_columns = {
                row["name"]
                for row in connection.execute("""
                    PRAGMA table_info(daily_claims_old)
                    """).fetchall()
            }
            #
            # Only migrate old rows if they already
            # contain all the fields needed by the
            # current daily-reward system.
            #
            required_migration_columns = {
                "user_id",
                "checkpoint_id",
                "checkpoint_date",
                "fan_gain",
                "reward_tier",
                "reward_data",
                "claimed_at",
            }
            if required_migration_columns.issubset(old_columns):
                connection.execute("""
                    INSERT OR IGNORE INTO daily_claims (
                        user_id,
                        checkpoint_id,
                        checkpoint_date,
                        fan_gain,
                        reward_tier,
                        reward_data,
                        claimed_at
                    )
                    SELECT
                        user_id,
                        checkpoint_id,
                        checkpoint_date,
                        fan_gain,
                        reward_tier,
                        reward_data,
                        claimed_at
                    FROM daily_claims_old
                    """)
            connection.execute("""
                DROP TABLE daily_claims_old
                """)
        launch = connection.execute("""
            SELECT value
            FROM game_metadata
            WHERE key = 'economy_launch_timestamp'
            """).fetchone()
        if launch is None:
            connection.execute(
                """
                INSERT INTO game_metadata (
                    key,
                    value
                )
                VALUES (
                    'economy_launch_timestamp',
                    ?
                )
                """,
                (datetime.now(timezone.utc).isoformat(),),
            )


def initialize_reward_tables() -> None:
    """Initialize reward metadata after numbered migrations create the schema."""
    with database_connection() as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO game_metadata (key, value)
            VALUES ('economy_launch_timestamp', ?)
            """,
            (datetime.now(timezone.utc).isoformat(),),
        )


def roll_daily_reward_tier() -> str:
    roll = random.randint(1, DAILY_REWARD_TOTAL_WEIGHT)
    cumulative = 0
    for tier, weight in DAILY_REWARD_WEIGHTS.items():
        cumulative += int(weight)
        if roll <= cumulative:
            return tier
    raise RuntimeError("Daily reward weights do not cover DAILY_REWARD_TOTAL_WEIGHT.")


def _current_club_id_for_viewer(viewer_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT club_id
            FROM club_memberships
            WHERE viewer_id = ? AND left_at IS NULL
            ORDER BY joined_at DESC
            LIMIT 1
            """,
            (str(viewer_id),),
        ).fetchone()
    return None if row is None else int(row["club_id"])


def get_latest_checkpoint_for_viewer(
    viewer_id: str | int,
    club_id=None,
) -> dict | None:
    club_id = club_id or _current_club_id_for_viewer(viewer_id)
    if club_id is None:
        return None
    history_lookup = load_historical_months(club_id)
    if not history_lookup:
        return None
    month_key = sorted(history_lookup)[-1]
    history = history_lookup[month_key]
    matched_member = None
    for member in history.get("members", []):
        if str(member.get("viewer_id")) == str(viewer_id):
            matched_member = member
            break
    if matched_member is None:
        return None
    daily_fans = matched_member.get("daily_fans", [])
    valid_indexes = [
        index
        for index, value in enumerate(daily_fans)
        if isinstance(value, int) and value > 0
    ]
    if len(valid_indexes) < 2:
        return None
    latest_index = valid_indexes[-1]
    if latest_index <= 0:
        return None
    previous_indexes = [index for index in valid_indexes if index < latest_index]
    if not previous_indexes:
        return None
    previous_index = previous_indexes[-1]
    latest_value = int(daily_fans[latest_index])
    previous_value = int(daily_fans[previous_index])
    fan_gain = max(0, latest_value - previous_value)
    try:
        checkpoint_date = (
            datetime.strptime(
                f"{month_key}-{latest_index:02d}",
                "%Y-%m-%d",
            )
            .date()
            .isoformat()
        )
    except ValueError:
        checkpoint_date = f"{month_key}-day-{latest_index}"
    return {
        "club_id": int(club_id),
        "checkpoint_id": f"daily:{month_key}:day-{latest_index}",
        "checkpoint_date": checkpoint_date,
        "month_key": month_key,
        "day_index": latest_index,
        "fan_gain": fan_gain,
        "current_fans": latest_value,
        "previous_fans": previous_value,
    }


def get_recent_checkpoints_for_viewer(viewer_id, limit=2, club_id=None):
    limit = max(1, int(limit))
    club_id = club_id or _current_club_id_for_viewer(viewer_id)
    if club_id is None:
        return []
    history_lookup = load_historical_months(club_id)
    final_date = effective_data_date()
    target_dates = [
        final_date - timedelta(days=days_ago)
        for days_ago in range(limit - 1, -1, -1)
    ]
    checkpoints = []
    found_member = False

    for data_date in target_dates:
        month_key = data_date.strftime("%Y-%m")
        history = history_lookup.get(month_key, {})
        member = next(
            (
                entry
                for entry in history.get("members", [])
                if str(entry.get("viewer_id")) == str(viewer_id)
            ),
            None,
        )
        daily_fans = member.get("daily_fans", []) if member else []
        found_member = found_member or member is not None
        day_index = int(data_date.day)

        current_fans = (
            int(daily_fans[day_index])
            if day_index < len(daily_fans)
            and isinstance(daily_fans[day_index], int)
            and daily_fans[day_index] > 0
            else 0
        )
        previous_fans = (
            int(daily_fans[day_index - 1])
            if day_index - 1 < len(daily_fans)
            and isinstance(daily_fans[day_index - 1], int)
            and daily_fans[day_index - 1] > 0
            else 0
        )
        fan_gain = (
            max(0, current_fans - previous_fans)
            if current_fans > 0 and previous_fans > 0
            else 0
        )

        checkpoints.append(
            {
                "club_id": int(club_id),
                "checkpoint_id": f"daily:{month_key}:day-{day_index}",
                "checkpoint_date": data_date.isoformat(),
                "month_key": month_key,
                "day_index": day_index,
                "fan_gain": fan_gain,
                "current_fans": current_fans,
                "previous_fans": previous_fans,
            }
        )

    return checkpoints if found_member else []


def _daily_eligibility_context(user_id: int):
    """Return public eligibility plus the exact linked viewer used for the snapshot."""
    initialize_reward_tables()
    user_id = int(user_id)
    with database_connection() as connection:
        player = connection.execute(
            "SELECT club_viewer_id FROM players WHERE user_id = ?", (user_id,)
        ).fetchone()
        if player is None:
            return False, "You do not have a game account yet.", None, None
        viewer_id = player["club_viewer_id"]
        if viewer_id is None or not str(viewer_id).strip():
            return False, "Your game account is not linked to a club identity.", None, None
    viewer_id = str(viewer_id)
    checkpoint = get_latest_checkpoint_for_viewer(viewer_id)
    if checkpoint is None:
        return False, "No valid daily historical checkpoint was found for your linked club identity.", None, viewer_id
    if checkpoint["fan_gain"] <= 0:
        return False, "You did not gain fans during the latest historical checkpoint.", checkpoint, viewer_id
    with database_connection() as connection:
        existing = connection.execute(
            "SELECT 1 FROM daily_claims WHERE user_id = ? AND checkpoint_id = ?",
            (user_id, checkpoint["checkpoint_id"]),
        ).fetchone()
    if existing is not None:
        return False, "You already claimed the reward for the latest checkpoint.", checkpoint, viewer_id
    return True, None, checkpoint, viewer_id


def get_daily_eligibility(user_id: int) -> tuple[bool, str | None, dict | None]:
    eligible, reason, checkpoint, _ = _daily_eligibility_context(user_id)
    return eligible, reason, checkpoint


def _grant_item(
    connection,
    user_id: int,
    item_key: str,
    quantity: int,
    now: str,
) -> None:
    quantity = int(quantity)
    if quantity <= 0:
        return
    apply_item_delta(connection, user_id, str(item_key), quantity, now)


def _grant_carats(
    connection,
    user_id: int,
    amount: int,
    reason: str,
    reference_type: str,
    reference_id: str,
    now: str,
    source_club_id=None,
    source_period_key=None,
) -> dict:
    amount = int(amount)
    balances = apply_carat_delta(connection, user_id, amount, now)
    if balances is None:
        raise ValueError("The game account no longer exists.")
    before, after = balances
    connection.execute(
        """
        INSERT INTO carat_transactions (
            user_id,
            amount,
            balance_before,
            balance_after,
            reason,
            reference_type,
            reference_id,
            source_club_id,
            source_period_key,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(user_id),
            amount,
            before,
            after,
            reason,
            reference_type,
            reference_id,
            source_club_id,
            source_period_key,
            now,
        ),
    )
    return {
        "amount": amount,
        "balance_before": before,
        "balance_after": after,
    }


def grant_rewards(
    connection,
    *,
    user_id: int,
    rewards: dict,
    reason: str,
    reference_type: str,
    reference_id: str,
    now: str,
    source_club_id=None,
    source_period_key=None,
) -> dict:
    if lock_carat_balance(connection, user_id) is None:
        raise ValueError("Game account does not exist.")
    granted = {
        "carats": None,
        "items": {},
        "enhanced_pulls": None,
    }
    carats = int(rewards.get("carats", 0))
    if carats:
        granted["carats"] = _grant_carats(
            connection=connection,
            user_id=user_id,
            amount=carats,
            reason=reason,
            reference_type=reference_type,
            reference_id=reference_id,
            now=now,
            source_club_id=source_club_id,
            source_period_key=source_period_key,
        )
    non_item_keys = {"carats"}
    for item_key, quantity in rewards.items():
        if item_key in non_item_keys:
            continue
        quantity = int(quantity)
        if quantity <= 0:
            continue
        _grant_item(
            connection=connection,
            user_id=user_id,
            item_key=item_key,
            quantity=quantity,
            now=now,
        )
        granted["items"][item_key] = quantity
    enhanced_trainee = int(rewards.get("enhanced_trainee_pulls", 0))
    enhanced_support = int(rewards.get("enhanced_support_pulls", 0))
    if enhanced_trainee or enhanced_support:
        granted["enhanced_pulls"] = grant_epic_daily_pulls(
            connection=connection,
            user_id=user_id,
            trainee_count=enhanced_trainee,
            support_count=enhanced_support,
            now=now,
        )
    return granted


def claim_daily_reward(user_id: int) -> dict:
    eligible, reason, checkpoint, viewer_id = _daily_eligibility_context(user_id)
    if not eligible:
        raise ValueError(reason or "The daily reward is not claimable.")
    user_id = int(user_id)
    tier = roll_daily_reward_tier()
    rewards = dict(DAILY_REWARDS[tier])
    reward_id = f"{checkpoint['checkpoint_id']}:user-{user_id}"
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        current = connection.execute(
            "SELECT club_viewer_id FROM players WHERE user_id=?", (user_id,)
        ).fetchone()
        membership = connection.execute(
            "SELECT club_id FROM club_memberships WHERE viewer_id=? AND left_at IS NULL "
            "ORDER BY joined_at DESC LIMIT 1", (viewer_id,)
        ).fetchone()
        if (current["club_viewer_id"] != viewer_id or membership is None
                or int(membership["club_id"]) != int(checkpoint["club_id"])):
            raise ValueError("Your linked club identity changed. Please try again.")
        if connection.execute(
            "SELECT 1 FROM daily_claims WHERE user_id=? AND checkpoint_id=?",
            (user_id, checkpoint["checkpoint_id"]),
        ).fetchone() is not None:
            raise ValueError("This daily reward has already been issued.")
        duplicate = connection.execute(
            """
            SELECT reward_id
            FROM reward_history
            WHERE reward_id = ?
            """,
            (reward_id,),
        ).fetchone()
        if duplicate is not None:
            raise ValueError("This daily reward has already been issued.")
        granted = grant_rewards(
            connection=connection,
            user_id=user_id,
            rewards=rewards,
            reason=f"Daily reward — {checkpoint['checkpoint_date']}",
            reference_type="daily_reward",
            reference_id=reward_id,
            now=now,
            source_club_id=checkpoint["club_id"],
            source_period_key=checkpoint["month_key"],
        )
        reward_record = {
            "tier": tier,
            "configured_rewards": rewards,
            "granted": granted,
            "checkpoint": checkpoint,
        }
        encoded_record = json.dumps(
            reward_record,
            ensure_ascii=False,
        )
        connection.execute(
            """
            INSERT INTO reward_history (
                reward_id,
                user_id,
                reward_type,
                reward_tier,
                reward_data,
                source_club_id,
                source_period_key,
                created_at
            )
            VALUES (?, ?, 'daily', ?, ?, ?, ?, ?)
            """,
            (
                reward_id,
                user_id,
                tier,
                encoded_record,
                int(checkpoint["club_id"]),
                checkpoint["month_key"],
                now,
            ),
        )
        connection.execute(
            """
            INSERT INTO daily_claims (
                user_id,
                checkpoint_id,
                checkpoint_date,
                fan_gain,
                reward_tier,
                reward_data,
                source_club_id,
                source_period_key,
                claimed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                checkpoint["checkpoint_id"],
                checkpoint["checkpoint_date"],
                int(checkpoint["fan_gain"]),
                tier,
                encoded_record,
                int(checkpoint["club_id"]),
                checkpoint["month_key"],
                now,
            ),
        )
    return {
        "reward_id": reward_id,
        "tier": tier,
        "rewards": rewards,
        "granted": granted,
        "checkpoint": checkpoint,
        "claimed_at": now,
    }


def get_recent_rewards(
    user_id: int,
    limit: int = 10,
) -> list[dict]:
    initialize_reward_tables()
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT
                reward_id,
                reward_type,
                reward_tier,
                reward_data,
                created_at
            FROM reward_history
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (int(user_id), int(limit)),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        try:
            item["reward_data"] = json.loads(item["reward_data"])
        except (TypeError, json.JSONDecodeError):
            pass
        result.append(item)
    return result
