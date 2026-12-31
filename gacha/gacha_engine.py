import random

from gacha.gacha_banners import get_banner, normalize_gacha_type
from gacha.gacha_names import build_support_name_lookup, build_trainee_name_lookup

RARITY_NAMES = {
    "trainee": {1: "1★", 2: "2★", 3: "3★"},
    "support": {1: "R", 2: "SR", 3: "SSR"},
}


def get_card_lookup(gacha_type):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type == "trainee":
        return build_trainee_name_lookup()
    if normalized_type == "support":
        return build_support_name_lookup()
    raise ValueError("Gacha type must be 'trainee' or 'support'.")


def get_pickup_ids(banner):
    pickup_ids = set()
    for pickup in banner.get("pickups", []):
        if not isinstance(pickup, (list, tuple)):
            continue
        if not pickup:
            continue
        if len(pickup) >= 3 and not bool(pickup[2]):
            continue
        try:
            card_id = int(pickup[0])
        except (TypeError, ValueError):
            continue
        pickup_ids.add(card_id)
    return pickup_ids


def build_weighted_pool(banner, gacha_type):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Gacha type must be 'trainee' or 'support'.")
    card_lookup = get_card_lookup(normalized_type)
    pickup_ids = get_pickup_ids(banner)
    lineup = banner.get("lineup", {})
    if not isinstance(lineup, dict):
        raise ValueError("The selected banner has an invalid lineup.")
    pool = []
    missing_card_ids = []
    for weight_value, card_ids in lineup.items():
        try:
            weight = int(weight_value)
        except (TypeError, ValueError):
            continue
        if weight <= 0:
            continue
        if not isinstance(card_ids, list):
            continue
        for raw_card_id in card_ids:
            try:
                card_id = int(raw_card_id)
            except (TypeError, ValueError):
                continue
            card_data = card_lookup.get(card_id)
            if not card_data:
                missing_card_ids.append(card_id)
                continue
            rarity = int(card_data.get("rarity", 0))
            pool.append(
                {
                    "id": card_id,
                    "display_name": card_data["display_name"],
                    "rarity": rarity,
                    "rarity_name": RARITY_NAMES[normalized_type].get(
                        rarity, str(rarity)
                    ),
                    "weight": weight,
                    "pickup": card_id in pickup_ids,
                }
            )
    if missing_card_ids:
        unique_missing = sorted(set(missing_card_ids))
        raise ValueError(
            "Some banner cards were missing "
            "from the card data: "
            + ", ".join(str(card_id) for card_id in unique_missing)
        )
    if not pool:
        raise ValueError("The selected banner has no valid cards in its lineup.")
    return pool


def weighted_roll(pool):
    if not pool:
        raise ValueError("Cannot roll from an empty pool.")
    weights = [entry["weight"] for entry in pool]
    selected = random.choices(population=pool, weights=weights, k=1)[0]
    # Return a copy so callers cannot accidentally
    # modify the shared pool entry.
    return selected.copy()


def get_rarity_pools(pool):
    rarity_pools = {1: [], 2: [], 3: []}
    for entry in pool:
        rarity = entry.get("rarity")
        if rarity in rarity_pools:
            rarity_pools[rarity].append(entry)
    return rarity_pools


def calculate_rarity_rates(pool):
    total_weight = sum(entry["weight"] for entry in pool)
    if total_weight <= 0:
        raise ValueError("The banner's total weight must be greater than zero.")
    rarity_weights = {1: 0, 2: 0, 3: 0}
    for entry in pool:
        rarity = entry.get("rarity")
        if rarity in rarity_weights:
            rarity_weights[rarity] += entry["weight"]
    return {
        rarity: rarity_weight / total_weight
        for rarity, rarity_weight in rarity_weights.items()
    }


def roll_normal_from_pool(pool):
    return weighted_roll(pool)


def roll_guaranteed_from_pool(pool):
    rarity_pools = get_rarity_pools(pool)
    middle_pool = rarity_pools[2]
    high_pool = rarity_pools[3]
    if not middle_pool:
        raise ValueError("The banner has no 2★ or SR cards for its guaranteed pull.")
    rates = calculate_rarity_rates(pool)
    # Preserve the banner's normal top-rarity rate.
    #
    # Example:
    # 3★ / SSR remains 3%.
    # The remaining 97% becomes 2★ / SR.
    high_rarity_chance = rates[3]
    if high_pool and random.random() < high_rarity_chance:
        return weighted_roll(high_pool)
    return weighted_roll(middle_pool)


def prepare_banner(gacha_type, banner_number=None):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Gacha type must be 'trainee' or 'support'.")
    banner = get_banner(normalized_type, banner_number)
    if not banner:
        raise ValueError("The requested banner does not exist.")
    pool = build_weighted_pool(banner, normalized_type)
    return (normalized_type, banner, pool)


def roll_one(gacha_type, banner_number=None):
    normalized_type, banner, pool = prepare_banner(gacha_type, banner_number)
    result = roll_normal_from_pool(pool)
    return {
        "gacha_type": normalized_type,
        "banner_number": banner["display_number"],
        "banner_id": banner.get("id"),
        "results": [result],
    }


def roll_ten(gacha_type, banner_number=None):
    normalized_type, banner, pool = prepare_banner(gacha_type, banner_number)
    results = []
    # Pulls 1–9 use normal banner rates.
    for _ in range(9):
        results.append(roll_normal_from_pool(pool))
    # Pull 10 guarantees:
    #
    # Trainee: 2★ or 3★
    # Support: SR or SSR
    results.append(roll_guaranteed_from_pool(pool))
    return {
        "gacha_type": normalized_type,
        "banner_number": banner["display_number"],
        "banner_id": banner.get("id"),
        "results": results,
    }


def roll_one_from_prepared_pool(gacha_type, banner, pool):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Invalid gacha type.")
    result = roll_normal_from_pool(pool)
    return {
        "gacha_type": normalized_type,
        "banner_number": banner["display_number"],
        "banner_id": banner.get("id"),
        "results": [result],
    }


def roll_ten_from_prepared_pool(gacha_type, banner, pool):
    normalized_type = normalize_gacha_type(gacha_type)
    if normalized_type is None:
        raise ValueError("Invalid gacha type.")
    results = []
    for _ in range(9):
        results.append(roll_normal_from_pool(pool))
    results.append(roll_guaranteed_from_pool(pool))
    return {
        "gacha_type": normalized_type,
        "banner_number": banner["display_number"],
        "banner_id": banner.get("id"),
        "results": results,
    }
