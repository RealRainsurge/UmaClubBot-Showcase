import json
import os
from collections import defaultdict
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GACHA_DATA_DIR = os.environ.get(
    "UMACLUB_GACHA_DATA_DIR",
    os.path.join(BASE_DIR, "Gacha Data"),
)


TRAINEE_VERSION_NAMES = {
    "new_year": "New Year",
    "fall_festival": "Fall Festival",
    "anime_collab": "Anime Collab",
    "summer_trip": "Summer Trip",
    "full_armor": "Full Armor",
    "grand_live": "Grand Live",
    "sports_fest": "Sports Festival",
    "tracen_ken": "Tracen Ken",
}


SUPPORT_RARITY_NAMES = {1: "R", 2: "SR", 3: "SSR"}


SUPPORT_TYPE_NAMES = {
    "speed": "Speed",
    "stamina": "Stamina",
    "power": "Power",
    "guts": "Guts",
    "intelligence": "Wit",
    "wit": "Wit",
    "friend": "Pal",
    "group": "Group",
}


def load_json_file(filename):
    path = os.path.join(GACHA_DATA_DIR, filename)
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Missing gacha data file: {path}")
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def format_version_name(version):
    if not version:
        return "Original"
    normalized = str(version).strip().lower()
    if normalized in TRAINEE_VERSION_NAMES:
        return TRAINEE_VERSION_NAMES[normalized]
    return normalized.replace("_", " ").title()


def get_trainee_display_name(card):
    name = card.get("name_en") or card.get("name_jp") or "Unknown Trainee"
    version = format_version_name(card.get("version"))
    return f"{name} ({version})"


def parse_release_date(value):
    if not value:
        return datetime.max
    try:
        return datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return datetime.max


def support_group_key(card):
    return (
        card.get("char_name", "Unknown Support"),
        int(card.get("rarity", 0)),
        card.get("type", "unknown"),
    )


def build_support_duplicate_numbers(support_cards):
    groups = defaultdict(list)
    for card in support_cards:
        # A support can be obtained through gacha, events, a shop, or a
        # trainer's displayed profile card.  Number all same-type variants
        # together so those entries are never ambiguous in inventory/decks.
        if "support_id" not in card:
            continue
        groups[support_group_key(card)].append(card)
    duplicate_numbers = {}
    for cards in groups.values():
        cards.sort(
            key=lambda card: (
                parse_release_date(card.get("release")),
                int(card.get("support_id", 0)),
            )
        )
        for position, card in enumerate(cards, start=1):
            support_id = int(card["support_id"])
            duplicate_numbers[support_id] = position
    return duplicate_numbers


def get_support_display_name(card, duplicate_numbers):
    support_id = int(card.get("support_id", 0))
    character_name = card.get("char_name") or "Unknown Support"
    rarity_value = int(card.get("rarity", 0))
    rarity_name = SUPPORT_RARITY_NAMES.get(rarity_value, f"Rarity {rarity_value}")
    support_type_value = card.get("type", "unknown")
    support_type_name = SUPPORT_TYPE_NAMES.get(
        support_type_value, support_type_value.replace("_", " ").title()
    )
    version_number = duplicate_numbers.get(support_id, 1)
    if version_number > 1:
        character_name = f"{character_name} {version_number}.0"
    return f"{character_name} ({rarity_name} {support_type_name})"


def build_trainee_name_lookup():
    character_cards = load_json_file("character-cards.json")
    lookup = {}
    for card in character_cards:
        if "card_id" not in card:
            continue
        card_id = int(card["card_id"])
        lookup[card_id] = {
            **card,
            "display_name": get_trainee_display_name(card),
            "rarity": int(card.get("rarity", 0)),
            "version": format_version_name(card.get("version")),
            "card": card,
        }
    return lookup


def build_support_name_lookup():
    support_cards = load_json_file("support-cards.json")
    duplicate_numbers = build_support_duplicate_numbers(support_cards)
    lookup = {}
    for card in support_cards:
        if "support_id" not in card:
            continue
        support_id = int(card["support_id"])
        lookup[support_id] = {
            **card,
            "display_name": get_support_display_name(card, duplicate_numbers),
            "rarity": int(card.get("rarity", 0)),
            "support_type": card.get("type"),
            "duplicate_number": duplicate_numbers.get(support_id, 1),
            "card": card,
        }
    return lookup
