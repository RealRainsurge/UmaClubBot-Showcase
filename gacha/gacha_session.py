from collections import OrderedDict

from gacha.gacha_banners import get_banner, normalize_gacha_type
from gacha.gacha_engine import (
    build_weighted_pool,
    roll_one_from_prepared_pool,
    roll_ten_from_prepared_pool,
)

CARATS_PER_PULL = 150


class GachaSession:
    def __init__(self, owner_id, gacha_type, banner_number=None):
        normalized_type = normalize_gacha_type(gacha_type)
        if normalized_type is None:
            raise ValueError("Gacha type must be 'trainee' or 'support'.")
        banner = get_banner(normalized_type, banner_number)
        if not banner:
            raise ValueError("The requested banner does not exist.")
        self.owner_id = owner_id
        self.gacha_type = normalized_type
        self.banner_number = banner["display_number"]
        self.banner_data = banner
        self.pool = build_weighted_pool(self.banner_data, self.gacha_type)
        self.total_pulls = 0
        self.carats_spent = 0
        self.exchange_points = 0
        self.high_rarity_count = 0
        self.latest_results = []
        # Stored as:
        #
        # {
        #     card_id: {
        #         "display_name": "...",
        #         "count": 2
        #     }
        # }
        #
        # OrderedDict preserves the order in
        # which high-rarity cards were obtained.
        self.high_rarity_collection = OrderedDict()

    @property
    def high_rarity_value(self):
        # 3 means:
        #
        # Trainee: 3★
        # Support: SSR
        return 3

    @property
    def high_rarity_label(self):
        if self.gacha_type == "trainee":
            return "3★"
        return "SSR"

    @property
    def type_label(self):
        if self.gacha_type == "trainee":
            return "Trainee"
        return "Support"

    def record_results(self, results):
        self.latest_results = list(results)
        pull_amount = len(results)
        self.total_pulls += pull_amount
        self.carats_spent += pull_amount * CARATS_PER_PULL
        self.exchange_points += pull_amount
        for result in results:
            if result.get("rarity") != self.high_rarity_value:
                continue
            self.add_high_rarity_card(result)

    def draw_one(self):
        pull_data = roll_one_from_prepared_pool(
            self.gacha_type, self.banner_data, self.pool
        )
        results = pull_data["results"]
        self.record_results(results)
        return results

    def draw_ten(self):
        pull_data = roll_ten_from_prepared_pool(
            self.gacha_type, self.banner_data, self.pool
        )
        results = pull_data["results"]
        self.record_results(results)
        return results

    def reset(self):
        self.total_pulls = 0
        self.carats_spent = 0
        self.exchange_points = 0
        self.high_rarity_count = 0
        self.latest_results = []
        self.high_rarity_collection.clear()

    def format_latest_results(self):
        if not self.latest_results:
            return "No pulls yet.\nUse **Draw 1** or **Draw 10** to begin."
        lines = []
        for index, result in enumerate(self.latest_results, start=1):
            display_name = result["display_name"]
            # Trainee results do not show their
            # rarity beside their names.
            #
            # Support display names already contain
            # rarity and type, such as:
            #
            # Yukino Bijin (SSR Wit)
            line = f"**{index}.** {display_name}"
            if result.get("pickup", False):
                line += " 🌟"
            lines.append(line)
        return "\n".join(lines)

    def format_high_rarity_collection(self):
        if not self.high_rarity_collection:
            return "None yet."
        lines = []
        for collection_entry in self.high_rarity_collection.values():
            display_name = collection_entry["display_name"]
            count = collection_entry["count"]
            if count > 1:
                lines.append(f"• {display_name} ×{count}")
            else:
                lines.append(f"• {display_name}")
        return "\n".join(lines)

    def get_statistics(self):
        return {
            "total_pulls": self.total_pulls,
            "carats_spent": self.carats_spent,
            "exchange_points": self.exchange_points,
            "high_rarity_count": self.high_rarity_count,
            "high_rarity_label": self.high_rarity_label,
        }

    def add_high_rarity_card(self, result):
        self.high_rarity_count += 1
        card_id = int(result["id"])
        if card_id not in self.high_rarity_collection:
            self.high_rarity_collection[card_id] = {
                "display_name": result["display_name"],
                "count": 0,
            }
        self.high_rarity_collection[card_id]["count"] += 1

    def get_featured_high_rarity_cards(self):
        featured_cards = {}
        for entry in self.pool:
            if not entry.get("pickup", False):
                continue
            if entry.get("rarity") != self.high_rarity_value:
                continue
            card_id = int(entry["id"])
            featured_cards[card_id] = entry.copy()
        return list(featured_cards.values())

    def exchange_card(self, card_id):
        if self.exchange_points < 200:
            raise ValueError("Not enough Exchange Points.")
        try:
            card_id = int(card_id)
        except (TypeError, ValueError):
            raise ValueError("Invalid exchange card.")
        featured_cards = self.get_featured_high_rarity_cards()
        selected_card = next(
            (card for card in featured_cards if int(card["id"]) == card_id), None
        )
        if selected_card is None:
            raise ValueError("That card is not available for exchange.")
        self.exchange_points -= 200
        self.add_high_rarity_card(selected_card)
        return selected_card
