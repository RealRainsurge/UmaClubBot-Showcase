import random

from gacha.gacha_banners import get_banner
from gacha.gacha_engine import build_weighted_pool

from .inventory import add_support_copy
from .star_pieces import acquire_trainee

ENHANCED_RARITY_WEIGHTS = {
    2: 79,
    3: 21,
}


def _weighted_card_choice(cards: list[dict]) -> dict:
    if not cards:
        raise ValueError("The enhanced pool contains no eligible cards.")
    weights = []
    for card in cards:
        raw_weight = card.get(
            "weight",
            card.get(
                "rate",
                card.get("probability", 1.0),
            ),
        )
        try:
            weight = float(raw_weight)
        except (TypeError, ValueError):
            weight = 1.0
        weights.append(max(0.0, weight))
    if sum(weights) <= 0:
        weights = [1.0] * len(cards)
    return dict(
        random.choices(
            cards,
            weights=weights,
            k=1,
        )[0]
    )


def _enhanced_roll(prepared_pool: list[dict]) -> dict:
    rarity = random.choices(
        population=[2, 3],
        weights=[
            ENHANCED_RARITY_WEIGHTS[2],
            ENHANCED_RARITY_WEIGHTS[3],
        ],
        k=1,
    )[0]
    rarity_pool = [
        card for card in prepared_pool if int(card.get("rarity", 0)) == rarity
    ]
    return _weighted_card_choice(rarity_pool)


def roll_enhanced_batch(
    gacha_type: str,
    count: int,
    banner: dict | None = None,
) -> list[dict]:
    banner = banner or get_banner(gacha_type, None)
    if not banner:
        raise ValueError(f"No current {gacha_type} banner exists.")
    pool = build_weighted_pool(
        banner,
        gacha_type,
    )
    return [_enhanced_roll(pool) for _ in range(int(count))]


def _add_trainee(
    connection,
    user_id: int,
    result: dict,
    now: str,
    reference_id: str,
) -> None:
    acquire_trainee(
        connection,
        user_id=user_id,
        result=result,
        now=now,
        spotlight_eligible=True,
        reference_type="enhanced_daily_trainee_pull",
        reference_id=reference_id,
    )


def _add_support(
    connection,
    user_id: int,
    result: dict,
    now: str,
) -> None:
    add_support_copy(connection, user_id, result["id"], now)


def grant_epic_daily_pulls(
    *,
    connection,
    user_id: int,
    trainee_count: int,
    support_count: int,
    now: str,
) -> dict:
    trainee_results = (
        roll_enhanced_batch("trainee", trainee_count) if trainee_count else []
    )
    support_results = (
        roll_enhanced_batch("support", support_count) if support_count else []
    )
    for index, result in enumerate(trainee_results, start=1):
        _add_trainee(
            connection,
            user_id,
            result,
            now,
            reference_id=f"{user_id}:{now}:{index}",
        )
    for result in support_results:
        _add_support(connection, user_id, result, now)
    return {
        "trainee_results": trainee_results,
        "support_results": support_results,
    }
