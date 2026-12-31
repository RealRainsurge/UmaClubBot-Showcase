import json
import os
from urllib.parse import urljoin

import requests

BASE_URL = "https://gametora.com"

MANIFEST_URL = "https://gametora.com/data/manifests/umamusume.json"

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

GACHA_DATA_DIR = os.environ.get(
    "UMACLUB_GACHA_DATA_DIR",
    os.path.join(BASE_DIR, "Gacha Data"),
)


DATASETS = {
    "character-cards": {
        "local_filename": "character-cards.json",
        "directory": "/data/umamusume/",
    },
    "support-cards": {
        "local_filename": "support-cards.json",
        "directory": "/data/umamusume/",
    },
    "char-standard": {
        "local_filename": "char-standard.json",
        "directory": "/data/umamusume/en/gacha/",
    },
    "support-standard": {
        "local_filename": "support-standard.json",
        "directory": "/data/umamusume/en/gacha/",
    },
}


def invalid_gacha_data_files():
    """Return missing or invalid runtime-cache filenames."""
    invalid = []
    for dataset_name, settings in DATASETS.items():
        filename = settings["local_filename"]
        path = os.path.join(GACHA_DATA_DIR, filename)
        try:
            with open(path, encoding="utf-8") as file:
                data = json.load(file)
            validate_dataset(dataset_name, data)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            invalid.append(filename)
    return invalid


def gacha_data_is_ready():
    return not invalid_gacha_data_files()


def normalize_hash(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    # The manifest may store just:
    #
    # b83e6f8a
    #
    # or:
    #
    # character-cards.b83e6f8a.json
    if value.endswith(".json"):
        filename = os.path.basename(value)
        parts = filename.split(".")
        if len(parts) >= 3:
            return parts[-2]
        return None
    # Treat plain short strings as possible hashes.
    if "/" not in value and "." not in value and len(value) >= 4:
        return value
    return None


def walk_manifest(value, path=""):
    """
    Produces every key path and value found
    inside a nested dictionary/list manifest.
    """
    results = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}/{key}" if path else str(key)
            results.append((child_path, child))
            results.extend(walk_manifest(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            child_path = f"{path}/{index}"
            results.append((child_path, child))
            results.extend(walk_manifest(child, child_path))
    return results


def find_direct_url(dataset_name, manifest_entries):
    """
    Finds a complete path already stored in
    the manifest, for example:

    /data/umamusume/character-cards.HASH.json
    """
    for path, value in manifest_entries:
        candidates = [path, value]
        for candidate in candidates:
            if not isinstance(candidate, str):
                continue
            if dataset_name in candidate and candidate.endswith(".json"):
                if candidate.startswith("http://") or candidate.startswith("https://"):
                    return candidate
                if "/data/" in candidate:
                    data_index = candidate.find("/data/")
                    return urljoin(BASE_URL, candidate[data_index:])
    return None


def find_dataset_hash(dataset_name, manifest_entries):
    """
    Handles manifests that map a logical
    dataset name to only its current hash.
    """
    for path, value in manifest_entries:
        normalized_path = str(path).replace("_", "-").lower()
        if dataset_name not in normalized_path:
            continue
        found_hash = normalize_hash(value)
        if found_hash:
            return found_hash
        if isinstance(value, dict):
            for possible_key in [
                "hash",
                "version",
                "file",
                "filename",
                "path",
                "src",
                "url",
            ]:
                found_hash = normalize_hash(value.get(possible_key))
                if found_hash:
                    return found_hash
    return None


def discover_dataset_urls(manifest):
    manifest_entries = walk_manifest(manifest)
    discovered = {}
    for dataset_name, settings in DATASETS.items():
        direct_url = find_direct_url(dataset_name, manifest_entries)
        if direct_url:
            discovered[dataset_name] = direct_url
            continue
        dataset_hash = find_dataset_hash(dataset_name, manifest_entries)
        if not dataset_hash:
            continue
        filename = f"{dataset_name}.{dataset_hash}.json"
        discovered[dataset_name] = urljoin(BASE_URL, settings["directory"] + filename)
    return discovered


def validate_dataset(dataset_name, data):
    if not isinstance(data, list):
        raise ValueError(
            f"{dataset_name} should contain "
            "a JSON list, but returned "
            f"{type(data).__name__}."
        )
    if not data:
        raise ValueError(f"{dataset_name} returned an empty list.")


def update_gacha_data():
    os.makedirs(GACHA_DATA_DIR, exist_ok=True)
    with requests.Session() as session:
        session.headers.update(
            {
                "User-Agent": ("Mozilla/5.0 UmaClubBot/1.0"),
                "Accept": ("application/json,text/plain,*/*"),
            }
        )
        print("[GACHA UPDATE] Downloading manifest...")
        manifest_response = session.get(MANIFEST_URL, timeout=30)
        manifest_response.raise_for_status()
        manifest = manifest_response.json()
        discovered_urls = discover_dataset_urls(manifest)
        missing = [
            dataset_name for dataset_name in DATASETS if dataset_name not in discovered_urls
        ]
        if missing:
            debug_path = os.path.join(GACHA_DATA_DIR, "manifest_debug.json")
            with open(debug_path, "w", encoding="utf-8") as file:
                json.dump(manifest, file, ensure_ascii=False, indent=2)
            raise RuntimeError(
                "Could not find these datasets "
                "inside the GameTora manifest: "
                + ", ".join(missing)
                + "\nA copy of the manifest was "
                f"saved to: {debug_path}"
            )
        print("[GACHA UPDATE] Located datasets:")
        for dataset_name in DATASETS:
            print(f"  {dataset_name}: {discovered_urls[dataset_name]}")
        temporary_files = []
        support_cards = None
        try:
            for dataset_name, settings in DATASETS.items():
                dataset_url = discovered_urls[dataset_name]
                print(f"[GACHA UPDATE] Downloading {dataset_name}...")
                response = session.get(dataset_url, timeout=60)
                response.raise_for_status()
                data = response.json()
                validate_dataset(dataset_name, data)
                if dataset_name == "support-cards":
                    support_cards = data
                final_path = os.path.join(GACHA_DATA_DIR, settings["local_filename"])
                temporary_path = final_path + ".tmp"
                temporary_files.append((temporary_path, final_path))
                with open(temporary_path, "w", encoding="utf-8") as file:
                    json.dump(data, file, ensure_ascii=False, indent=2)
            # Only overwrite existing data after
            # all four downloads succeed.
            for temporary_path, final_path in temporary_files:
                os.replace(temporary_path, final_path)
            sources_path = os.path.join(GACHA_DATA_DIR, "sources.json")
            with open(sources_path, "w", encoding="utf-8") as file:
                json.dump(discovered_urls, file, ensure_ascii=False, indent=2)
            print()
            print("[GACHA UPDATE] All gacha data updated successfully.")
            # Scenario metadata is optional for startup resilience, but when
            # available it comes from the same manifest and support-card list.
            _refresh_scenario_catalogue(session, manifest, support_cards)
        except Exception:
            for temporary_path, _ in temporary_files:
                if os.path.isfile(temporary_path):
                    os.remove(temporary_path)
            raise


def _refresh_scenario_catalogue(session, manifest, support_cards=None):
    from Game.scenario_catalogue import fetch_catalogue

    try:
        fetch_catalogue(session, manifest, GACHA_DATA_DIR, support_cards=support_cards)
    except (requests.RequestException, OSError, ValueError, TypeError) as error:
        # Do not invalidate otherwise successful gacha data or replace the
        # last-known-good scenario catalogue when the optional source fails.
        print(f"[SCENARIO LINKS] Catalogue refresh skipped: {type(error).__name__}: {error}")
        return False
    print("[SCENARIO LINKS] Global scenario catalogue refreshed.")
    return True


def ensure_scenario_catalogue():
    """Bootstrap the optional catalogue if the existing gacha cache is valid."""
    from Game.scenario_catalogue import read_catalogue, select_global_scenario

    try:
        select_global_scenario(read_catalogue(GACHA_DATA_DIR))
        return False
    except ValueError:
        pass
    try:
        with requests.Session() as session:
            session.headers.update({
                "User-Agent": "Mozilla/5.0 UmaClubBot/1.0",
                "Accept": "application/json,text/plain,*/*",
            })
            response = session.get(MANIFEST_URL, timeout=30)
            response.raise_for_status()
            return _refresh_scenario_catalogue(session, response.json())
    except (requests.RequestException, OSError, ValueError, TypeError) as error:
        print(f"[SCENARIO LINKS] Catalogue bootstrap skipped: {type(error).__name__}: {error}")
        return False


def ensure_gacha_data():
    """Download GameTora data when the local runtime cache is unusable."""
    invalid = invalid_gacha_data_files()
    if not invalid:
        return False
    print(
        "[GACHA UPDATE] Runtime cache is missing or invalid: "
        + ", ".join(invalid)
    )
    update_gacha_data()
    remaining = invalid_gacha_data_files()
    if remaining:
        raise RuntimeError(
            "GameTora update completed without producing valid runtime data: "
            + ", ".join(remaining)
        )
    return True


if __name__ == "__main__":
    update_gacha_data()
