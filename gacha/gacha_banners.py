import json
import os
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GACHA_DATA_DIR = os.environ.get(
    "UMACLUB_GACHA_DATA_DIR",
    os.path.join(BASE_DIR, "Gacha Data"),
)


BANNER_FILES = {"trainee": "char-standard.json", "support": "support-standard.json"}


def load_json_file(filename):
    path = os.path.join(GACHA_DATA_DIR, filename)
    if not os.path.isfile(path):
        # GameTora's cache is runtime data and is intentionally excluded from
        # Git. A clean installation can initialize before its first updater
        # pass, so an absent cache represents an empty pool rather than a
        # fatal database-migration error.
        return []
    with open(path, encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, list):
        raise ValueError(f"{filename} must contain a JSON list.")
    return data


def normalize_gacha_type(gacha_type):
    if not isinstance(gacha_type, str):
        return None
    normalized = gacha_type.strip().lower()
    aliases = {
        "trainee": "trainee",
        "trainees": "trainee",
        "character": "trainee",
        "characters": "trainee",
        "char": "trainee",
        "support": "support",
        "supports": "support",
        "support-card": "support",
        "support-cards": "support",
    }
    return aliases.get(normalized)


def load_banners(gacha_type):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Gacha type must be 'trainee' or 'support'.")
    filename = BANNER_FILES[normalized_type]
    return load_json_file(filename)


def get_banner_sort_key(banner):
    start = banner.get("start", 0)
    internal_id = banner.get("id", 0)
    try:
        start = int(start)
    except (TypeError, ValueError):
        start = 0
    try:
        internal_id = int(internal_id)
    except (TypeError, ValueError):
        internal_id = 0
    return (start, internal_id)


def get_numbered_banners(gacha_type):
    banners = load_banners(gacha_type)
    sorted_banners = sorted(banners, key=get_banner_sort_key)
    numbered_banners = []
    for display_number, banner in enumerate(sorted_banners, start=1):
        numbered_banner = banner.copy()
        numbered_banner["display_number"] = display_number
        numbered_banners.append(numbered_banner)
    return numbered_banners


def get_banner_count(gacha_type):
    return len(get_numbered_banners(gacha_type))


def get_banner(gacha_type, banner_number=None):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Gacha type must be 'trainee' or 'support'.")
    numbered_banners = get_numbered_banners(normalized_type)
    if not numbered_banners:
        return None
    # No banner number means the newest banner.
    if banner_number is None:
        return numbered_banners[-1]
    try:
        banner_number = int(banner_number)
    except (TypeError, ValueError):
        return None
    if banner_number < 1 or banner_number > len(numbered_banners):
        return None
    # Display banner #1 is stored at index 0.
    return numbered_banners[banner_number - 1]


def get_latest_banner(gacha_type):
    return get_banner(gacha_type)


def get_banner_dates(banner):
    start_timestamp = banner.get("start")
    end_timestamp = banner.get("end")
    start_date = None
    end_date = None
    try:
        start_date = datetime.fromtimestamp(
            int(start_timestamp), tz=timezone.utc
        ).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        pass
    try:
        end_date = datetime.fromtimestamp(int(end_timestamp), tz=timezone.utc).strftime(
            "%Y-%m-%d"
        )
    except (TypeError, ValueError, OSError):
        pass
    return (start_date, end_date)
