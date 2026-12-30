from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .scenario_links import is_scenario_linked

PAL_MLB_BASE_POOL = 500


def get_pal_pool(limit_break, rarity, support_id):
    from .stats import get_support_strength_multiplier

    strength = get_support_strength_multiplier(rarity, limit_break)
    pool = PAL_MLB_BASE_POOL * strength
    if is_scenario_linked(support_id):
        pool *= 2.0
    return int(round(pool))


def set_pal_allocation(
    user_id, team_slot, deck_slot, support_id, allocation, rarity=3, limit_break=4,
):
    values = {
        k: int(allocation.get(k, 0))
        for k in ("speed", "stamina", "power", "guts", "wit")
    }
    if any(v < 0 for v in values.values()):
        raise ValueError("Pal allocations cannot be negative.")
    required = get_pal_pool(limit_break, rarity, support_id)
    allocated = sum(values.values())
    if allocated > required:
        raise ValueError(
            f"This Pal card can allocate up to {required:,} stat points; "
            f"you entered {allocated:,}."
        )
    now = utc_now_string()
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        row = connection.execute(
            "SELECT support_id, limit_break FROM support_decks "
            "WHERE user_id=? AND team_slot=? AND deck_slot=?",
            (int(user_id), int(team_slot), int(deck_slot)),
        ).fetchone()
        if (row is None or row["support_id"] != int(support_id)
                or row["limit_break"] != int(limit_break)):
            raise ValueError("That Pal card or its limit break changed. Open the allocation again.")
        connection.execute(
            """INSERT INTO pal_support_allocations (user_id,team_slot,deck_slot,support_id,speed,stamina,power,guts,wit,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id,team_slot,deck_slot) DO UPDATE SET support_id=excluded.support_id,speed=excluded.speed,stamina=excluded.stamina,power=excluded.power,guts=excluded.guts,wit=excluded.wit,updated_at=excluded.updated_at""",
            (
                int(user_id),
                int(team_slot),
                int(deck_slot),
                int(support_id),
                values["speed"],
                values["stamina"],
                values["power"],
                values["guts"],
                values["wit"],
                now,
            ),
        )
    return values


def save_pal_allocation_for_display(
    *, user_id, team_slot, deck_slot, support_id, allocation, rarity, limit_break,
):
    """Save an allocation and refresh only the affected build, off the UI thread."""
    from .stats import cache_uma_stats
    from .support_decks import get_allocated_support_copies, get_effective_support_copies

    saved = set_pal_allocation(
        user_id=user_id, team_slot=team_slot, deck_slot=deck_slot,
        support_id=support_id, allocation=allocation, rarity=rarity,
        limit_break=limit_break,
    )
    updated = cache_uma_stats(user_id, team_slot)
    if updated is None:
        raise ValueError("The equipped trainee could not be recalculated.")
    return (
        saved, updated, get_effective_support_copies(user_id, support_id),
        get_allocated_support_copies(user_id, support_id),
    )


def get_pal_allocation(user_id, team_slot, deck_slot, support_id=None):
    with database_connection() as connection:
        row = connection.execute(
            "SELECT * FROM pal_support_allocations WHERE user_id=? AND team_slot=? AND deck_slot=?",
            (int(user_id), int(team_slot), int(deck_slot)),
        ).fetchone()
    if row is None or (
        support_id is not None and int(row["support_id"]) != int(support_id)
    ):
        return None
    return {k: int(row[k]) for k in ("speed", "stamina", "power", "guts", "wit")}


def clear_pal_allocation(user_id, team_slot, deck_slot, connection=None):
    owns = connection is None
    if owns:
        ctx = database_connection()
        connection = ctx.__enter__()
    try:
        connection.execute(
            "DELETE FROM pal_support_allocations WHERE user_id=? AND team_slot=? AND deck_slot=?",
            (int(user_id), int(team_slot), int(deck_slot)),
        )
    finally:
        if owns:
            ctx.__exit__(None, None, None)
