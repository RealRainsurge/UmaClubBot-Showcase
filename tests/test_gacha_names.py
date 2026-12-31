import unittest

from gacha.gacha_names import build_support_duplicate_numbers, get_support_display_name


class SupportCardDisplayNameTests(unittest.TestCase):
    def test_all_acquisition_types_share_duplicate_numbering(self):
        cards = [
            {
                "support_id": 10,
                "char_name": "Silence Suzuka",
                "rarity": 3,
                "type": "speed",
                "obtained": "gacha",
                "release": "2021-02-24",
            },
            {
                "support_id": 20,
                "char_name": "Silence Suzuka",
                "rarity": 3,
                "type": "speed",
                "obtained": "shop",
                "release": "2021-12-22",
            },
            {
                "support_id": 30,
                "char_name": "Silence Suzuka",
                "rarity": 3,
                "type": "speed",
                "obtained": "story_event",
                "release": "2022-05-01",
            },
        ]

        numbers = build_support_duplicate_numbers(cards)

        self.assertEqual(numbers, {10: 1, 20: 2, 30: 3})
        self.assertEqual(
            get_support_display_name(cards[1], numbers),
            "Silence Suzuka 2.0 (SSR Speed)",
        )
        self.assertEqual(
            get_support_display_name(cards[2], numbers),
            "Silence Suzuka 3.0 (SSR Speed)",
        )

