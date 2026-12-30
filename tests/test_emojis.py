"""Public copy uses working Unicode fallbacks, without server emoji IDs."""
import unittest
from Game import emojis


class EmojiMappingTests(unittest.TestCase):
    def test_public_emoji_fallbacks(self):
        constants = [name for name in dir(emojis) if name.endswith("_EMOJI")]
        self.assertGreaterEqual(len(constants), 40)
        for name in constants:
            value = getattr(emojis, name)
            self.assertIsInstance(value, str)
            self.assertTrue(value)
            self.assertNotIn("<:", value)
