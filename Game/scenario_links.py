from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from gacha.gacha_names import build_support_name_lookup

from .carat_balance import lock_carat_balance
from .database import database_connection, utc_now_string
from .scenario_notices import create_notice
from .scenario_catalogue import ScenarioCatalogueError, read_catalogue, select_global_scenario

BASE_DIR = Path(__file__).resolve().parent
SCENARIO_LINK_PATH = BASE_DIR / "scenario_linked_cards.json"
SCENARIO_STATE_PATH = BASE_DIR / "scenario_link_state.json"
_RECONCILIATION_LOCK = threading.Lock()
# Only a successful reconciliation publishes a new automatic link set to
# in-process stat calculations. A cache/read failure retains the last one.
_ACTIVE_AUTO_IDS = None
SCENARIO_LINK_STATE_KEY = "scenario_linked_support_card_ids"


class ScenarioLinkConfigurationError(RuntimeError):
    """The scenario-link file cannot safely be reconciled right now."""


def _read_configuration():
    try:
        raw_bytes = SCENARIO_LINK_PATH.read_bytes()
        raw = json.loads(raw_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ScenarioLinkConfigurationError(
            "Scenario-linked card configuration is unavailable or invalid."
        ) from error
    return raw, raw_bytes


def _configuration_mode(raw):
    mode = raw.get("mode", "manual") if isinstance(raw, dict) else "manual"
    if mode not in ("manual", "auto"):
        raise ScenarioLinkConfigurationError("Scenario link mode must be 'manual' or 'auto'.")
    return mode


def automatic_scenario_links_enabled():
    try:
        raw, _ = _read_configuration()
        return _configuration_mode(raw) == "auto"
    except ScenarioLinkConfigurationError:
        return False


def _manual_card_ids(raw):
    if isinstance(raw, dict):
        values = raw.get("support_cards", raw.get("support_card_ids"))
    elif isinstance(raw, list):
        values = raw
    else:
        values = None
    if not isinstance(values, list):
        raise ScenarioLinkConfigurationError(
            "Scenario-linked card configuration must contain a list of cards."
        )
    # Most production configuration uses stable numeric card IDs.  Do not
    # require the downloaded GameTora cache merely to read those IDs: the
    # cache is intentionally runtime-only and is absent in a clean CI clone.
    # Build the display-name lookup only when a non-numeric card reference
    # actually needs it.
    name_to_id = None

    def resolve_display_name(text):
        nonlocal name_to_id
        if name_to_id is None:
            name_to_id = {}
            for support_id, support_data in build_support_name_lookup().items():
                display_name = str(support_data.get("display_name", "")).strip()
                if display_name:
                    name_to_id[display_name.casefold()] = int(support_id)
        return name_to_id.get(text.casefold())
    result = set()
    unknown_cards = []
    for value in values:
        if type(value) is int and value > 0:
            result.add(value)
            continue
        if not isinstance(value, str) or not value.strip():
            raise ScenarioLinkConfigurationError(
                "Scenario-linked cards must be positive IDs or support card names."
            )
        text = value.strip()
        if text.isascii() and text.isdecimal():
            support_id = int(text)
            if support_id == 0:
                raise ScenarioLinkConfigurationError(
                    "Scenario-linked card IDs must be positive."
                )
            result.add(support_id)
            continue
        support_id = resolve_display_name(text)
        if support_id is None:
            unknown_cards.append(text)
            continue
        result.add(support_id)
    if unknown_cards:
        raise ScenarioLinkConfigurationError(
            "Unknown scenario-linked support card(s): "
            + ", ".join(unknown_cards)
        )
    return result


def _load_candidate():
    raw, raw_bytes = _read_configuration()
    if _configuration_mode(raw) == "auto":
        from gacha.gacha_import import GACHA_DATA_DIR
        try:
            scenario = select_global_scenario(read_catalogue(GACHA_DATA_DIR))
        except ScenarioCatalogueError as error:
            raise ScenarioLinkConfigurationError(str(error)) from error
        return set(scenario.card_ids), scenario.signature, scenario
    return _manual_card_ids(raw), hashlib.sha256(raw_bytes).hexdigest(), None


def _load_scenario_linked_cards_with_signature():
    cards, signature, _ = _load_candidate()
    return cards, signature


def load_scenario_linked_cards():
    try:
        raw, _ = _read_configuration()
        if _configuration_mode(raw) == "auto" and _ACTIVE_AUTO_IDS is not None:
            return set(_ACTIVE_AUTO_IDS)
        # The manually entered list remains a startup fallback and explicit
        # override; never use an un-reconciled automatic candidate for stats.
        return _manual_card_ids(raw)
    except (ScenarioLinkConfigurationError, OSError, ValueError, TypeError):
        return set(_ACTIVE_AUTO_IDS or ())


def is_scenario_linked(support_id):
    try:
        return int(support_id) in load_scenario_linked_cards()
    except (TypeError, ValueError):
        return False


def scenario_multiplier(support_type, linked):
    if not linked:
        return 1.0
    support_type = str(support_type or "").lower()
    if support_type in {"pal", "group"}:
        return 2.0
    return 1.5


def _load_legacy_previous():
    """Read the pre-PostgreSQL local state file when it still exists.

    The file was suitable for a long-lived local SQLite installation, but a
    hosted container can be replaced at any deploy.  It is therefore only a
    one-time migration source; the durable baseline lives in game_metadata.
    """
    try:
        raw = json.loads(SCENARIO_STATE_PATH.read_text(encoding="utf-8"))
        return {
            "support_card_ids": {
                int(x) for x in raw.get("support_card_ids", [])
            },
            "source_signature": raw.get("source_signature"),
        }
    except Exception:
        return None


def _load_previous(connection):
    row = connection.execute(
        """
        SELECT value
        FROM game_metadata
        WHERE key = ?
        """,
        (SCENARIO_LINK_STATE_KEY,),
    ).fetchone()
    if row is not None:
        try:
            raw = json.loads(row["value"])
            return {
                "support_card_ids": {
                    int(x) for x in raw.get("support_card_ids", [])
                },
                "source_signature": raw.get("source_signature"),
                "scenario": raw.get("scenario"),
            }
        except (TypeError, ValueError, json.JSONDecodeError):
            # A corrupt durable baseline must not turn a reload into a mass
            # unequip. Re-baseline safely instead.
            return None
    return _load_legacy_previous()


def _save_previous(connection, card_ids, source_signature, scenario=None):
    payload = json.dumps(
        {
            "support_card_ids": sorted(int(card_id) for card_id in card_ids),
            "source_signature": source_signature,
            "scenario": scenario.metadata() if scenario else None,
        },
        separators=(",", ":"),
    )
    connection.execute(
        """
        INSERT INTO game_metadata (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (SCENARIO_LINK_STATE_KEY, payload),
    )


def sync_scenario_link_changes():
    # Startup and periodic checks may run in different worker threads.
    with _RECONCILIATION_LOCK:
        return _sync_scenario_link_changes()


def _result_error(error):
    return {
        "changed_card_ids": [],
        "unequipped_instances": 0,
        "affected_teams": 0,
        "notified_users": 0,
        "retained_instances": 0,
        "initialized": False,
        "configuration_error": str(error),
        "scenario": None,
        "source_changed": False,
    }


def _restore_last_automatic_ids():
    """Recover the last committed IDs after restart if the provider is down."""
    global _ACTIVE_AUTO_IDS
    if _ACTIVE_AUTO_IDS is not None or not automatic_scenario_links_enabled():
        return
    with database_connection() as connection:
        previous = _load_previous(connection)
    if previous is not None:
        _ACTIVE_AUTO_IDS = frozenset(previous["support_card_ids"])
    else:
        # Fresh database: preserve the explicit manual fallback until the
        # first valid automatic catalogue. Do not invent or persist a reset.
        try:
            raw, _ = _read_configuration()
            _ACTIVE_AUTO_IDS = frozenset(_manual_card_ids(raw))
        except (ScenarioLinkConfigurationError, OSError, ValueError, TypeError):
            pass


def _sync_scenario_link_changes():
    global _ACTIVE_AUTO_IDS
    try:
        current, source_signature, scenario = _load_candidate()
    except (ScenarioLinkConfigurationError, OSError, ValueError, TypeError) as error:
        _restore_last_automatic_ids()
        return _result_error(error)
    affected_teams = set()
    removed_instances = 0
    retained_instances = 0
    notified_users = 0
    initialized = False
    with database_connection() as connection:
        previous = _load_previous(connection)
        if previous and scenario:
            prior_scenario = previous.get("scenario")
            if isinstance(prior_scenario, dict):
                prior_start = prior_scenario.get("start_en")
                prior_id = prior_scenario.get("id")
                if type(prior_start) is int and (
                    scenario.start_en < prior_start
                    or (scenario.start_en == prior_start and scenario.scenario_id != prior_id)
                ):
                    _ACTIVE_AUTO_IDS = frozenset(previous["support_card_ids"])
                    return _result_error("Stale or ambiguous Global scenario catalogue; retained last known links.")
                if scenario.scenario_id == prior_id and not previous["support_card_ids"].issubset(
                    scenario.catalogue_card_ids
                ):
                    _ACTIVE_AUTO_IDS = frozenset(previous["support_card_ids"])
                    return _result_error("Previously linked cards are missing from the support catalogue; retained last known links.")
        source_changed = previous is None or previous.get("source_signature") != source_signature
        # No prior baseline means this is the first run on this database (or a
        # deploy after the old local state file was lost). A reload must never
        # clear decks merely because the baseline did not survive the host.
        if previous is None:
            changed = set()
            initialized = True
        elif previous.get("source_signature") == source_signature:
            # The JSON file itself is unchanged. Card-data cache reloads and
            # container restarts must never alter equipped decks.
            changed = set()
        else:
            changed = current.symmetric_difference(previous["support_card_ids"])
        if changed:
            from .stats import normalize_support_type

            now = utc_now_string()
            placeholders = ",".join("?" for _ in changed)
            changed_ids = tuple(sorted(changed))
            users = connection.execute(
                f"SELECT DISTINCT user_id FROM support_decks WHERE support_id IN ({placeholders})",
                changed_ids,
            ).fetchall()
            # Serialize with race entry and loadout changes for affected accounts.
            user_ids = [
                uid for uid in sorted(int(row["user_id"]) for row in users)
                if lock_carat_balance(connection, uid) is not None
            ]
            notices = {}
            if user_ids:
                user_slots = ",".join("?" for _ in user_ids)
                rows = connection.execute(
                    f"""
                    SELECT d.user_id, d.team_slot, d.deck_slot, d.support_id,
                           p.support_id AS allocation_support_id
                    FROM support_decks d
                    LEFT JOIN pal_support_allocations p
                      ON p.user_id=d.user_id AND p.team_slot=d.team_slot
                     AND p.deck_slot=d.deck_slot AND p.support_id=d.support_id
                    WHERE d.support_id IN ({placeholders})
                      AND d.user_id IN ({user_slots})
                    ORDER BY d.user_id,d.team_slot,d.deck_slot
                    """,
                    (*changed_ids, *user_ids),
                ).fetchall()
                support_details = dict(scenario.support_details) if scenario else {}
                if any(
                    normalize_support_type(support_details.get(sid)) == "unknown"
                    for sid in {int(row["support_id"]) for row in rows}
                ):
                    try:
                        support_details.update(build_support_name_lookup())
                    except (OSError, ValueError, TypeError):
                        # Unclassified supports are retained rather than
                        # destructively assuming they are Pal or Group.
                        pass
                for row in rows:
                    uid, team, slot, sid = (
                        int(row["user_id"]), int(row["team_slot"]),
                        int(row["deck_slot"]), int(row["support_id"]),
                    )
                    info = support_details.get(sid, {})
                    support_type = normalize_support_type(info)
                    if support_type == "unknown" and row["allocation_support_id"] is not None:
                        support_type = "pal"
                    unequip = support_type in {"pal", "group"}
                    if unequip:
                        connection.execute(
                            "UPDATE support_decks SET support_id=NULL, limit_break=NULL, updated_at=? "
                            "WHERE user_id=? AND team_slot=? AND deck_slot=? AND support_id=?",
                            (now,uid,team,slot,sid),
                        )
                        connection.execute(
                            "DELETE FROM pal_support_allocations WHERE user_id=? AND team_slot=? AND deck_slot=?",
                            (uid,team,slot),
                        )
                        removed_instances += 1
                    else:
                        retained_instances += 1
                    affected_teams.add((uid,team))
                    notices.setdefault(uid,[]).append({
                        "support_id": sid,
                        "name": str(info.get("display_name") or info.get("char_name") or f"Support #{sid}"),
                        "type": support_type, "team_slot": team, "deck_slot": slot,
                        "linked": sid in current, "unequipped": unequip,
                    })
                for uid, changes in notices.items():
                    create_notice(connection,uid,scenario.metadata() if scenario else None,changes)
                notified_users = len(notices)
        if source_changed:
            _save_previous(connection, current, source_signature, scenario)
    # Publish only after the DB transaction commits. Any failure before this
    # point retains the old active snapshot and cannot partially change decks.
    _ACTIVE_AUTO_IDS = frozenset(current) if scenario is not None else None
    if affected_teams:
        from .stats import cache_uma_stats

        for user_id, team_slot in affected_teams:
            try:
                cache_uma_stats(user_id, team_slot)
            except Exception:
                pass
    return {
        "changed_card_ids": sorted(changed),
        "unequipped_instances": removed_instances,
        "affected_teams": len(affected_teams),
        "notified_users": notified_users,
        "retained_instances": retained_instances,
        "initialized": initialized,
        "configuration_error": None,
        "scenario": scenario.metadata() if scenario else None,
        "source_changed": source_changed,
    }
