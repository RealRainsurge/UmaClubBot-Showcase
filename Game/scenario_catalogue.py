"""Validated Global scenario links derived from GameTora's public catalogue.

The data manifest publishes scenario timestamps per server, linked character
IDs, and support-card release dates. Use the Global fields only; a Japanese
release or a predicted future scenario must not change a trainer's deck.
"""

from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


FILENAME = "scenario-link-catalogue.json"
DATA_URL = "https://gametora.com/data/umamusume/"
SCHEMA_VERSION = 1


class ScenarioCatalogueError(ValueError):
    """The provider catalogue is incomplete, invalid, or not yet usable."""


@dataclass(frozen=True)
class GlobalScenario:
    scenario_id: int
    name: str
    start_en: int
    card_ids: frozenset[int]
    catalogue_card_ids: frozenset[int]
    support_details: dict

    def metadata(self):
        return {"id": self.scenario_id, "name": self.name, "start_en": self.start_en}

    @property
    def signature(self):
        # A new upstream file hash alone is not a gameplay change.
        content = json.dumps(
            {"mode": "auto", "scenario_id": self.scenario_id,
             "start_en": self.start_en, "card_ids": sorted(self.card_ids)},
            sort_keys=True, separators=(",", ":"),
        )
        return hashlib.sha256(content.encode()).hexdigest()


def _positive_int(value, label):
    if type(value) is not int or value <= 0:
        raise ScenarioCatalogueError(f"Invalid {label}.")
    return value


def _release_date(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ScenarioCatalogueError("Invalid Global support release date.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ScenarioCatalogueError("Invalid Global support release date.") from error
    if value != parsed.isoformat():
        raise ScenarioCatalogueError("Invalid Global support release date.")
    return value


def normalize_catalogue(scenarios, support_cards):
    """Keep only the authoritative fields needed for automatic link detection."""
    if not isinstance(scenarios, list) or not scenarios:
        raise ScenarioCatalogueError("Scenario dataset is missing or empty.")
    if not isinstance(support_cards, list) or not support_cards:
        raise ScenarioCatalogueError("Support-card dataset is missing or empty.")

    normalized_scenarios = []
    scenario_ids = set()
    for row in scenarios:
        if not isinstance(row, dict):
            raise ScenarioCatalogueError("Invalid scenario record.")
        scenario_id = _positive_int(row.get("id"), "scenario ID")
        if scenario_id in scenario_ids:
            raise ScenarioCatalogueError("Duplicate scenario ID.")
        scenario_ids.add(scenario_id)
        name = row.get("name_en")
        if not isinstance(name, str) or not name.strip():
            raise ScenarioCatalogueError("Missing scenario name.")
        start = row.get("start_en")
        if start is not None:
            _positive_int(start, "Global scenario start timestamp")
            try:
                datetime.fromtimestamp(start, tz=timezone.utc)
            except (ValueError, OSError, OverflowError) as error:
                raise ScenarioCatalogueError("Invalid Global scenario start timestamp.") from error
        characters = row.get("scenario_linked_characters")
        if not isinstance(characters, list):
            raise ScenarioCatalogueError("Missing scenario link character list.")
        links = []
        for character in characters:
            if not isinstance(character, dict):
                raise ScenarioCatalogueError("Invalid scenario link character.")
            char_id = _positive_int(character.get("char_id"), "linked character ID")
            unreleased = character.get("unreleased_servers", [])
            if not isinstance(unreleased, list) or any(not isinstance(x, str) for x in unreleased):
                raise ScenarioCatalogueError("Invalid scenario link server availability.")
            links.append({"char_id": char_id, "unreleased_servers": unreleased})
        normalized_scenarios.append({
            "id": scenario_id, "name_en": name.strip(), "start_en": start,
            "scenario_linked_characters": links,
        })

    cards = []
    card_ids = set()
    for row in support_cards:
        if not isinstance(row, dict):
            raise ScenarioCatalogueError("Invalid support-card record.")
        support_id = _positive_int(row.get("support_id"), "support-card ID")
        char_id = _positive_int(row.get("char_id"), "support character ID")
        if support_id in card_ids:
            raise ScenarioCatalogueError("Duplicate support-card ID.")
        card_ids.add(support_id)
        cards.append({
            "support_id": support_id, "char_id": char_id,
            "release_en": _release_date(row.get("release_en")),
            "type": row.get("type"),
            "char_name": row.get("name_en_gl") or row.get("char_name"),
        })
    if not any(c["release_en"] for c in cards):
        raise ScenarioCatalogueError("Support catalogue has no Global release dates.")
    return {"version": SCHEMA_VERSION, "scenarios": normalized_scenarios, "support_cards": cards}


def select_global_scenario(catalogue, now=None):
    """Pick the most recently released Global scenario, not the highest ID."""
    if not isinstance(catalogue, dict) or catalogue.get("version") != SCHEMA_VERSION:
        raise ScenarioCatalogueError("Unsupported scenario-link catalogue version.")
    data = normalize_catalogue(catalogue.get("scenarios"), catalogue.get("support_cards"))
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ScenarioCatalogueError("Scenario selection requires a timezone-aware clock.")
    now = now.astimezone(timezone.utc)
    released = [s for s in data["scenarios"]
                if s["start_en"] is not None and s["start_en"] <= now.timestamp()]
    if not released:
        raise ScenarioCatalogueError("No released Global scenario was found.")
    newest = max(s["start_en"] for s in released)
    latest = [s for s in released if s["start_en"] == newest]
    if len(latest) != 1:
        raise ScenarioCatalogueError("Multiple Global scenarios share the latest start.")
    scenario = latest[0]
    char_ids = {row["char_id"] for row in scenario["scenario_linked_characters"]
                if "en" not in row["unreleased_servers"]}
    matches = [c for c in data["support_cards"] if c["char_id"] in char_ids]
    # A real scenario with no links (e.g. Trackblazer) is valid, but a missing
    # join for all advertised links is unsafe to interpret as no linked cards.
    if char_ids and not matches:
        raise ScenarioCatalogueError("No support-card records match the advertised linked characters.")
    today = now.date().isoformat()
    card_ids = frozenset(c["support_id"] for c in matches
                         if c["release_en"] is not None and c["release_en"] <= today)
    return GlobalScenario(
        scenario["id"], scenario["name_en"], scenario["start_en"], card_ids,
        frozenset(c["support_id"] for c in data["support_cards"]),
        {c["support_id"]: c for c in data["support_cards"]},
    )


def read_catalogue(directory):
    try:
        raw = json.loads((Path(directory) / FILENAME).read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("version") != SCHEMA_VERSION:
            raise ScenarioCatalogueError("Unsupported scenario-link catalogue version.")
        return normalize_catalogue(raw.get("scenarios"), raw.get("support_cards"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ScenarioCatalogueError("No valid automatic scenario catalogue is available.") from error


def _dataset_url(manifest, key):
    # The top-level 'scenarios' dataset is distinct from 'static/scenarios'
    # and 'scenario-names'; never substring-match the latter two.
    if not isinstance(manifest, dict):
        raise ScenarioCatalogueError("Invalid GameTora manifest.")
    version = manifest.get(key)
    if not isinstance(version, str) or re.fullmatch(r"[0-9a-fA-F]{8,64}", version) is None:
        raise ScenarioCatalogueError(f"Missing or invalid GameTora {key} dataset hash.")
    return f"{DATA_URL}{key}.{version}.json"


def fetch_catalogue(session, manifest, directory, *, support_cards=None):
    """Publish a compact, validated pair of datasets from one manifest.

    Failure leaves the prior cache untouched. The existing gacha refresh
    passes its newly downloaded support-card list to avoid a duplicate fetch.
    """
    scenarios_url = _dataset_url(manifest, "scenarios")
    support_url = _dataset_url(manifest, "support-cards")
    response = session.get(scenarios_url, timeout=30)
    response.raise_for_status()
    scenarios = response.json()
    if support_cards is None:
        response = session.get(support_url, timeout=60)
        response.raise_for_status()
        support_cards = response.json()
    catalogue = normalize_catalogue(scenarios, support_cards)
    # Check the actionable Global join before publishing, not merely JSON shape.
    select_global_scenario(catalogue)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=directory, prefix=".scenario-links-",
            suffix=".tmp", delete=False,
        ) as file:
            temporary = Path(file.name)
            json.dump(catalogue, file, ensure_ascii=False, separators=(",", ":"))
        os.replace(temporary, directory / FILENAME)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return catalogue
