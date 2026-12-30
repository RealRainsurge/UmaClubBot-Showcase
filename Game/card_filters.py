"""Shared parsing and matching for banner/inventory browsing filters."""

from .scenario_links import is_scenario_linked
from .stats import normalize_support_type

SUPPORT_CATEGORY_FILTERS = {
    "speed",
    "stamina",
    "power",
    "guts",
    "wit",
    "pal",
    "group",
    "scenario link",
}


def normalize_support_category_filter(value):
    normalized = str(value or "").strip().lower().replace("_", " ").replace("-", " ")
    normalized = " ".join(normalized.split())
    aliases = {
        "intelligence": "wit",
        "wisdom": "wit",
        "friend": "pal",
        "scenario": "scenario link",
        "scenario linked": "scenario link",
        "scenariolink": "scenario link",
    }
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in SUPPORT_CATEGORY_FILTERS else None


def get_banner_pickup_ids(banner):
    pickup_ids = []
    for pickup in banner.get("pickups", []):
        if not isinstance(pickup, (list, tuple)) or not pickup:
            continue
        if len(pickup) >= 3 and not bool(pickup[2]):
            continue
        try:
            card_id = int(pickup[0])
        except (TypeError, ValueError):
            continue
        if card_id not in pickup_ids:
            pickup_ids.append(card_id)
    return pickup_ids


def support_matches_category(support_id, card_data, category):
    if category is None:
        return True
    if category == "scenario link":
        return is_scenario_linked(support_id)
    return normalize_support_type(card_data) == category


def parse_inventory_filters(inventory_type, value):
    text = str(value or "").strip().lower().replace("-", " ").replace("_", " ")
    text = " ".join(text.split())
    if not text:
        return None, None
    if inventory_type == "trainee":
        normalized = (
            text.replace("stars", "")
            .replace("star", "")
            .replace("★", "")
            .replace("base", "")
            .replace("current", "")
            .replace("level", "")
            .strip()
        )
        locked_aliases = {"locked", "not unlocked", "unowned"}
        if normalized in locked_aliases:
            normalized = "0"
        if normalized not in {"0", "1", "2", "3", "4", "5"}:
            raise ValueError(
                "Trainee filters must be current-star level `1` through `5`, "
                "or `0` for not-unlocked trainees with Star Pieces."
            )
        return None, int(normalized)
    text = text.replace("scenario linked", "scenario_link").replace(
        "scenario link", "scenario_link"
    )
    category = None
    rarity = None
    rarity_aliases = {
        "1": 1,
        "r": 1,
        "2": 2,
        "sr": 2,
        "3": 3,
        "ssr": 3,
    }
    for token in text.split():
        if token in {"rarity", "type"}:
            continue
        if token in rarity_aliases:
            parsed_rarity = rarity_aliases[token]
            if rarity is not None and rarity != parsed_rarity:
                raise ValueError("Choose only one support rarity.")
            rarity = parsed_rarity
            continue
        parsed_category = normalize_support_category_filter(
            token.replace("scenario_link", "scenario link")
        )
        if parsed_category is None:
            raise ValueError(
                "Support filters may use a type "
                "(`speed`, `stamina`, `power`, `guts`, `wit`, `pal`, "
                "`group`, `scenario link`) and/or rarity (`R`, `SR`, `SSR`)."
            )
        if category is not None and category != parsed_category:
            raise ValueError("Choose only one support-card type.")
        category = parsed_category
    return category, rarity


def filter_trainee_inventory(trainee_rows, piece_rows, star_filter):
    """Apply the current-star/locked trainee inventory filter."""
    trainee_rows = list(trainee_rows)
    piece_rows = list(piece_rows)
    if star_filter is None:
        return trainee_rows, piece_rows

    owned_card_ids = {int(row["card_id"]) for row in trainee_rows}
    if int(star_filter) == 0:
        return [], [
            row
            for row in piece_rows
            if int(row["card_id"]) not in owned_card_ids
            and int(row.get("quantity", 0)) > 0
        ]

    filtered_trainees = [
        row
        for row in trainee_rows
        if int(row.get("current_stars", 0)) == int(star_filter)
    ]
    filtered_card_ids = {int(row["card_id"]) for row in filtered_trainees}
    return filtered_trainees, [
        row for row in piece_rows if int(row["card_id"]) in filtered_card_ids
    ]


def trainee_inventory_sort_key(row, trainee_lookup):
    """Sort owned trainees first by current stars, then locked by base stars."""
    card_id = int(row["card_id"])
    star_pieces = int(row.get("star_pieces", 0))
    if bool(row.get("owned")):
        return (
            0,
            -int(row.get("current_stars", 0)),
            -star_pieces,
            -card_id,
        )
    base_stars = int(
        trainee_lookup.get(card_id, {}).get(
            "rarity", row.get("base_stars", 0)
        )
    )
    return (1, -base_stars, -star_pieces, -card_id)
