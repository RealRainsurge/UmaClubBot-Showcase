"""Repeatable, offline checks for the exhibition setup and browser API.

Run: python -m unittest discover -s docs/demo -p test_race_demo.py
"""
import json
import random
import threading
import unittest
import urllib.error
import urllib.request

from play_race import (
    MAX_STAT, choose_actions, default_profiles, make_race,
    opponent_actions, parse_stats, random_profiles, resolve_turn,
)
from serve_race import LocalDemoServer


class RaceSetupTests(unittest.TestCase):
    def test_default_builds_and_custom_conditions(self):
        profiles = default_profiles()
        profiles[0] = (1200, 900, 850, 800, 1000)
        race = make_race(7, profiles, "dirt", 2400)
        self.assertEqual(race.conditions.distance_category, "medium")
        self.assertEqual(race.conditions.surface, "dirt")
        self.assertEqual(race.teams[1][0].race_stats["speed"], 1200)
        self.assertEqual(race.teams[1][0].stamina_remaining, 900)
        self.assertEqual(len(race.teams[2]), 3)

    def test_random_profiles_reproducible_and_within_cap(self):
        a = random_profiles(random.Random(10))
        self.assertEqual(a, random_profiles(random.Random(10)))
        self.assertNotEqual(a, random_profiles(random.Random(11)))
        self.assertEqual(len(a), 6)
        self.assertTrue(all(len(row) == 5 and all(500 <= n <= MAX_STAT for n in row) for row in a))

    def test_invalid_setup(self):
        for raw in ("1000 1000 1000", "0 1 1 1 1", "1201 1 1 1 1", "12.5 1 1 1 1"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_stats(raw)
        for surface, distance in (("grass", 1600), ("turf", 1601), ("dirt", 3700)):
            with self.subTest(surface=surface, distance=distance), self.assertRaises(ValueError):
                make_race(7, surface=surface, distance=distance)
        self.assertEqual(parse_stats("1200, 1000, 900, 800, 1100"), (1200, 1000, 900, 800, 1100))

    def test_default_auto_race_completes(self):
        race = make_race(20261230)
        for _ in range(100):
            resolve_turn(race, choose_actions(race, automatic=True), opponent_actions(race))
            if race.completed:
                break
        self.assertTrue(race.completed)
        self.assertEqual(race.winning_uma_name, "Azure 1")
        self.assertEqual(race.turn_number - 1, 17)


class BrowserAPITests(unittest.TestCase):
    def setUp(self):
        self.server = LocalDemoServer(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.config = self.request("/api/config")

    def tearDown(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def request(self, path, body=None, *, permitted=True):
        headers = {}
        data = None
        if body is not None:
            headers = {"Content-Type": "application/json",
                       "X-Demo-Token": self.config["token"] if permitted else "invalid"}
            data = json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.read() if path == "/" else json.load(response)

    def test_custom_exhibition_played_through_real_browser_api(self):
        self.assertIn(b"UmaClubBot exhibition", self.request("/"))
        profiles = [list(row) for row in random_profiles(random.Random(99))]
        starter = {"seed": 99, "profiles": profiles, "surface": "dirt", "distance": 2400}
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request("/api/start", starter, permitted=False)
        self.assertEqual(rejected.exception.code, 403)
        rejected.exception.close()
        race = self.request("/api/start", starter)
        self.assertEqual(race["distance"], 2400)
        self.assertEqual(race["surface"], "dirt")
        self.assertEqual([r["stats"]["speed"] for r in race["racers"]], [row[0] for row in profiles])
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request("/api/turn", {"turn": 1, "actions": ["p1", "r", "r"]})
        self.assertEqual(rejected.exception.code, 400)
        rejected.exception.close()
        race = self.request("/api/turn", {"turn": 1, "actions": ["r", "s", "r"]})
        self.assertEqual(race["turn"], 2)
        self.assertTrue(race["events"])
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.request("/api/turn", {"turn": 1, "auto": True})
        self.assertEqual(rejected.exception.code, 400)
        rejected.exception.close()
        for _ in range(100):
            if race["completed"]:
                break
            race = self.request("/api/turn", {"turn": race["turn"], "auto": True})
        self.assertTrue(race["completed"])
        self.assertTrue(race["winner"])
        self.assertEqual(race, self.request("/api/state"))


if __name__ == "__main__":
    unittest.main()
