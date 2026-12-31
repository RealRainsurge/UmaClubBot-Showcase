"""Provider-owned representative Support Card entitlements.

An in-game Trainer profile can expose one displayed Support Card.  It is
available to the linked player in UmaClubBot, but it is *not* a gacha pull and
never increments ``copies_owned``.  This module keeps that distinction
explicit, including when a Trainer changes the displayed card later.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime

from gacha.gacha_names import build_support_name_lookup

from .carat_balance import lock_carat_balance
from .database import database_connection, table_exists, utc_now_string
from .game_config import COPIES_REQUIRED_PER_LIMIT_BREAK
from .pal_allocations import clear_pal_allocation
from .stats import normalize_support_type


def _integer(value, *, minimum=None, maximum=None):
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    if minimum is not None and result < int(minimum):
        return None
    if maximum is not None and result > int(maximum):
        return None
    return result


def _profile_card_mapping(payload, depth=0):
    """Return the first profile mapping which explicitly identifies a card."""
    if depth > 5:
        return None
    if isinstance(payload, Mapping):
        if "support_card_id" in payload:
            return payload
        # Current uma.moe responses keep this in trainer/profile data.  Check
        # those deterministic locations before walking any auxiliary data.
        for key in ("trainer", "profile", "data"):
            candidate = payload.get(key)
            found = _profile_card_mapping(candidate, depth + 1)
            if found is not None:
                return found
        for candidate in payload.values():
            found = _profile_card_mapping(candidate, depth + 1)
            if found is not None:
                return found
    elif isinstance(payload, (list, tuple)):
        for candidate in payload:
            found = _profile_card_mapping(candidate, depth + 1)
            if found is not None:
                return found
    return None


def extract_displayed_support_card(profile_payload):
    """Parse uma.moe's displayed Support Card fields without guessing.

    ``None`` means the response did not contain a usable representative-card
    record, so callers must leave any existing entitlement untouched rather
    than accidentally revoking it due to a malformed provider response.
    """
    mapping = _profile_card_mapping(profile_payload)
    if mapping is None:
        return None
    support_id = _integer(mapping.get("support_card_id"), minimum=1)
    limit_break = _integer(mapping.get("limit_break_count", 0), minimum=0, maximum=4)
    if support_id is None or limit_break is None:
        return None
    return {"support_id": support_id, "limit_break": limit_break}


def get_displayed_support_card(user_id, connection=None):
    owns_connection = connection is None
    if owns_connection:
        context = database_connection()
        connection = context.__enter__()
    try:
        if not table_exists(connection, "displayed_support_cards"):
            return None
        row = connection.execute(
            """
            SELECT user_id, viewer_id, support_id, limit_break,
                   provider_fetched_at, updated_at
            FROM displayed_support_cards
            WHERE user_id = ?
            """,
            (int(user_id),),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        if owns_connection:
            context.__exit__(None, None, None)


def _inventory_effective_copies(connection, user_id, support_id):
    row = connection.execute(
        """
        SELECT copies_owned, crystal_uncaps_used
        FROM support_inventory
        WHERE user_id = ? AND support_id = ?
        """,
        (int(user_id), int(support_id)),
    ).fetchone()
    if row is None:
        return 0
    return int(row["copies_owned"]) + int(row["crystal_uncaps_used"])


def _revalidate_support_decks(
    connection,
    *,
    user_id,
    support_ids,
    displayed_support_id,
    displayed_limit_break,
    force_unequip_support_ids=(),
):
    """Keep only deck entries still backed by bot-owned/displayed copies."""
    user_id = int(user_id)
    force_unequip_support_ids = {int(value) for value in force_unequip_support_ids}
    affected_teams = set()
    removed = 0
    now = utc_now_string()
    for support_id in sorted({int(value) for value in support_ids if value is not None}):
        rows = connection.execute(
            """
            SELECT team_slot, deck_slot, limit_break
            FROM support_decks
            WHERE user_id = ? AND support_id = ?
            ORDER BY team_slot ASC, deck_slot ASC
            """,
            (user_id, support_id),
        ).fetchall()
        if not rows:
            continue
        available = _inventory_effective_copies(connection, user_id, support_id)
        if displayed_support_id is not None and int(displayed_support_id) == support_id:
            available += int(displayed_limit_break) + 1
        allocated = 0
        force = support_id in force_unequip_support_ids
        for row in rows:
            required = COPIES_REQUIRED_PER_LIMIT_BREAK[int(row["limit_break"])]
            keep = not force and allocated + required <= available
            if keep:
                allocated += required
                continue
            team_slot = int(row["team_slot"])
            deck_slot = int(row["deck_slot"])
            clear_pal_allocation(user_id, team_slot, deck_slot, connection=connection)
            connection.execute(
                """
                UPDATE support_decks
                SET support_id = NULL, limit_break = NULL, updated_at = ?
                WHERE user_id = ? AND team_slot = ? AND deck_slot = ?
                """,
                (now, user_id, team_slot, deck_slot),
            )
            affected_teams.add((user_id, team_slot))
            removed += 1
    return affected_teams, removed


def revoke_stale_displayed_support_card(connection, user_id, viewer_id):
    """Revoke provider-only copies in the identity transaction, keeping owned copies."""
    previous = get_displayed_support_card(user_id, connection=connection)
    if previous is None or previous["viewer_id"] == viewer_id:
        return
    support_id = int(previous["support_id"])
    connection.execute("DELETE FROM displayed_support_cards WHERE user_id=?", (int(user_id),))
    # Any existing Pal allocations tied to this now-revoked profile are invalid.
    has_pal_allocation = connection.execute(
        "SELECT 1 FROM pal_support_allocations WHERE user_id=? AND support_id=? LIMIT 1",
        (int(user_id), support_id),
    ).fetchone()
    affected, _ = _revalidate_support_decks(
        connection, user_id=user_id, support_ids={support_id},
        displayed_support_id=None, displayed_limit_break=0,
        force_unequip_support_ids={support_id} if has_pal_allocation else (),
    )
    for owner, slot in affected:
        connection.execute(
            """
            UPDATE teams SET cached_speed=0, cached_stamina=0, cached_power=0,
                cached_guts=0, cached_wit=0, updated_at=?
            WHERE user_id=? AND slot_number=?
            """,
            (utc_now_string(), owner, slot),
        )


def _cache_affected_teams(affected_teams):
    if not affected_teams:
        return
    from .stats import cache_uma_stats

    for user_id, team_slot in sorted(affected_teams):
        try:
            cache_uma_stats(user_id, team_slot)
        except Exception:
            # An unfilled / incomplete team is harmless here.  Its deck was
            # still made valid, and normal later edits will rebuild its cache.
            pass


def sync_displayed_support_card(
    user_id,
    viewer_id,
    support_id,
    limit_break,
    *,
    provider_fetched_at=None,
):
    """Upsert one verified profile card and revoke unsupported old deck use."""
    user_id = int(user_id)
    viewer_id = str(viewer_id)
    support_id = _integer(support_id, minimum=1)
    limit_break = _integer(limit_break, minimum=0, maximum=4)
    if support_id is None or limit_break is None:
        raise ValueError("The displayed support card is incomplete.")
    support_lookup = build_support_name_lookup()
    if support_id not in support_lookup:
        raise ValueError("The displayed support card is not in the current card data.")
    now = utc_now_string()
    fetched_at = str(provider_fetched_at or now)
    with database_connection() as connection:
        if lock_carat_balance(connection, user_id) is None:
            raise ValueError("Game account does not exist.")
        account = connection.execute(
            "SELECT club_viewer_id FROM players WHERE user_id=?", (user_id,)
        ).fetchone()
        if account["club_viewer_id"] != viewer_id:
            raise ValueError("The displayed card came from a no-longer-linked profile.")
        previous = get_displayed_support_card(user_id, connection=connection)
        if previous and previous["viewer_id"] == viewer_id and provider_fetched_at:
            try:
                stale = datetime.fromisoformat(str(previous["provider_fetched_at"])) > datetime.fromisoformat(fetched_at)
            except (TypeError, ValueError):
                stale = False
            if stale:
                return {
                    "changed": False,
                    "previous_support_id": int(previous["support_id"]),
                    "support_id": int(previous["support_id"]),
                    "limit_break": int(previous["limit_break"]),
                    "unequipped_instances": 0,
                }
        connection.execute(
            """
            INSERT INTO support_inventory (
                user_id, support_id, copies_owned, crystal_uncaps_used,
                first_obtained_at, updated_at
            ) VALUES (?, ?, 0, 0, ?, ?)
            ON CONFLICT(user_id, support_id) DO NOTHING
            """,
            (user_id, support_id, now, now),
        )
        connection.execute(
            """
            INSERT INTO displayed_support_cards (
                user_id, viewer_id, support_id, limit_break,
                provider_fetched_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                viewer_id = excluded.viewer_id,
                support_id = excluded.support_id,
                limit_break = excluded.limit_break,
                provider_fetched_at = excluded.provider_fetched_at,
                updated_at = excluded.updated_at
            """,
            (user_id, viewer_id, support_id, limit_break, fetched_at, now),
        )
        previous_support_id = (
            int(previous["support_id"]) if previous is not None else None
        )
        previous_limit_break = (
            int(previous["limit_break"]) if previous is not None else None
        )
        card_changed = previous_support_id != support_id
        limit_break_changed = previous_limit_break != limit_break
        forced = set()
        if card_changed and previous_support_id is not None:
            previous_data = support_lookup.get(previous_support_id, {})
            if normalize_support_type(previous_data) == "pal":
                # Pal allocations are specific to the exact displayed card;
                # changing it always removes the old Pal from every deck.
                forced.add(previous_support_id)
        affected_teams, removed = _revalidate_support_decks(
            connection,
            user_id=user_id,
            support_ids={previous_support_id, support_id},
            displayed_support_id=support_id,
            displayed_limit_break=limit_break,
            force_unequip_support_ids=forced,
        )
    _cache_affected_teams(affected_teams)
    return {
        "changed": bool(card_changed or limit_break_changed),
        "previous_support_id": previous_support_id,
        "support_id": support_id,
        "limit_break": limit_break,
        "unequipped_instances": removed,
    }


def sync_displayed_support_card_from_profile(
    user_id,
    viewer_id,
    profile_payload,
    *,
    provider_fetched_at=None,
):
    card = extract_displayed_support_card(profile_payload)
    if card is None:
        return {"status": "ignored_missing_card"}
    try:
        result = sync_displayed_support_card(
            user_id,
            viewer_id,
            card["support_id"],
            card["limit_break"],
            provider_fetched_at=provider_fetched_at,
        )
    except ValueError as error:
        return {"status": "ignored_unknown_card", "reason": str(error)}
    return {"status": "synced", **result}


def _active_linked_trainers(club_id):
    """Load active links without retaining a connection during provider I/O."""
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT links.user_id, links.viewer_id
            FROM trainer_links AS links
            JOIN club_memberships AS memberships
              ON memberships.viewer_id = links.viewer_id
             AND memberships.club_id = ?
             AND memberships.left_at IS NULL
            WHERE links.unlinked_at IS NULL
            ORDER BY links.user_id ASC
            """,
            (int(club_id),),
        ).fetchall()
        return [(row["user_id"], row["viewer_id"]) for row in rows]


async def sync_displayed_support_cards_for_club(club_id, provider_client):
    """Refresh active linked Trainers after a successful club sync.

    Keep provider requests sequential and subject to the shared client limits;
    offload database work so other Discord interactions can keep responding.
    """
    links = await asyncio.to_thread(_active_linked_trainers, club_id)
    summary = {"eligible": len(links), "synced": 0, "changed": 0, "ignored": 0, "errors": 0}
    for user_id, viewer_id in links:
        try:
            response = await provider_client.fetch_profile(viewer_id)
            result = await asyncio.to_thread(
                sync_displayed_support_card_from_profile,
                user_id,
                viewer_id,
                response.payload,
                provider_fetched_at=response.fetched_at.isoformat(),
            )
            if result["status"] == "synced":
                summary["synced"] += 1
                summary["changed"] += int(bool(result["changed"]))
            else:
                summary["ignored"] += 1
        except Exception as error:
            summary["errors"] += 1
            print(
                "[DISPLAYED SUPPORT] "
                f"viewer={viewer_id} skipped: {type(error).__name__}: {error}"
            )
    return summary
