import json
from pathlib import Path
from unittest import TestCase, mock

from Game.legend_races import _hydrate_legend
from Game.race_dialogue import LEGEND_LINES, LEGEND_ENCOUNTERS, legend_line, legend_encounter, raid_encounter, raid_result_dialogue, RAID_ENCOUNTERS
from Game.race_engine import RaceConditions, calculate_pre_race_stats, get_distance_category
from Game.race_result_dialogue import LEGEND_RESULT_LINES, LEGEND_ENCOUNTER_RESULT_LINES, legend_result_dialogue


def configured_legends():
    config = Path(__file__).resolve().parents[1] / "Legend Data" / "daily_legends.json"
    return {
        row["card_id"]: row
        for row in json.loads(config.read_text(encoding="utf-8"))["legends"]
        if row.get("enabled")
    }


class LegendContentTest(TestCase):
    def test_historically_corrected_config(self):
        # JRA, NAR, and JBIS historical records, with the 1993 Arima chosen
        # deliberately for Teio's anime outfit rather than the valid 1991 Derby.
        expected = {
            100302: ("Arima Kinen [G1] {1993}", "Nakayama", "turf", 2500),
            100402: ("Nihon Tampa Sho [OP] {1977}", "Nakayama", "turf", 1800),
            101201: ("Queen Elizabeth II Cup [G1] {1994}", "Kyoto", "turf", 2400),
            102202: ("Mile Championship [G1] {2003}", "Kyoto", "turf", 1600),
            103802: ("Hakodate Sprint Stakes [G3] {2011}", "Hakodate", "turf", 1200),
            104002: ("Cosmos Sho [OP] {1986}", "Hakodate", "turf", 1700),
            105602: ("Kikuka Sho [G1] {1997}", "Kyoto", "turf", 3000),
            105902: ("Yushun Himba (Japanese Oaks) [G1] {1997}", "Tokyo", "turf", 2400),
            105201: ("YS Derby Jockey Special [F8] {2004}", "Kochi", "dirt", 1300),
            105202: ("Soft Girls' Gathering [Soft G3] {2019}", "Martha Farm (Exhibition)", "dirt", 1600),
            105901: ("Queen Elizabeth II Cup [G1] {1998}", "Kyoto", "turf", 2200),
            107101: ("Takamatsunomiya Hai [G2] {1989}", "Chukyo", "turf", 2000),
            107201: ("Satsuki Sho [G1] {1988}", "Tokyo", "turf", 2000),
            103401: ("Tokyo Daishoten [Local Major] {1988}", "Ooi", "dirt", 3000),
            104601: ("Tokyo Daishoten [Jpn1] {2010}", "Ooi", "dirt", 2000),
        }
        config = configured_legends()
        for card_id, race in expected.items():
            with self.subTest(card_id=card_id):
                row = config[card_id]
                self.assertEqual(tuple(row[k] for k in ("race_name", "venue", "surface", "distance_meters")), race)

    def test_all_enabled_race_conditions_and_base_dialogue(self):
        config = configured_legends()
        self.assertEqual(set(config), set(LEGEND_LINES))
        self.assertEqual(set(config), set(LEGEND_RESULT_LINES))
        cards = {cid: {"char_id": row["char_id"]} for cid, row in config.items()}
        names = {cid: {"display_name": row["display_name"]} for cid, row in config.items()}
        build = dict.fromkeys(("speed", "stamina", "power", "guts", "wit"), 1100.0)
        aptitudes = dict.fromkeys(("turf", "dirt", "sprint", "mile", "medium", "long"), "A")
        lines = []
        with mock.patch("Game.legend_races.load_raw_trainee_cards", return_value=cards), mock.patch(
            "Game.legend_races.build_trainee_name_lookup", return_value=names
        ), mock.patch("Game.race_result_dialogue.load_raw_trainee_cards", return_value={}):
            for cid, row in config.items():
                with self.subTest(card_id=cid):
                    legend = _hydrate_legend(row, "2026-12-30")
                    category = get_distance_category(row["distance_meters"])
                    self.assertEqual(legend["distance_category"], category)
                    conditions = RaceConditions(row["surface"], category, row["distance_meters"], row["bonus_stats"], row["race_name"], row["venue"])
                    result = calculate_pre_race_stats(build, aptitudes, 0.0, conditions)
                    self.assertTrue(all(v > 0 for v in result["race_stats"].values()))
                    trio = [legend_line(legend)]
                    for won in (False, True):
                        line = legend_result_dialogue(legend, -1, won)
                        self.assertEqual(line[0][0], row["display_name"])
                        trio.append(line[0][1])
                    for line in trio:
                        self.assertTrue(line.strip())
                        self.assertLessEqual(len(line), 250)
                        self.assertNotIn("\r", line)
                        self.assertNotIn("\n", line)
                    self.assertEqual(len(set(trio)), 3)
                    lines.extend(trio)
        self.assertEqual(len(set(lines)), len(lines))
        self.assertNotIn("Inari", LEGEND_LINES[104501])
        self.assertNotIn("114", LEGEND_RESULT_LINES[105202]["legend_wins"])

    def test_all_verified_matchups_dispatch_and_share_stable_titles(self):
        ledger_path = Path(__file__).resolve().parents[1] / "docs" / "legend_matchup_sources.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        config = configured_legends()
        historical = {(row["card_id"], row["challenger_id"]): row for row in ledger}
        actual = {(cid, rival) for cid, group in LEGEND_ENCOUNTERS.items() for rival in group}
        self.assertEqual(actual, set(historical))
        self.assertEqual(actual, set(LEGEND_ENCOUNTER_RESULT_LINES))
        self.assertEqual(len(actual), 147)
        self.assertEqual(sum(row["kind"] == "historical_starter" for row in ledger), 146)
        self.assertEqual(len({row["title_key"] for row in ledger}), 68)
        self.assertEqual(len({row["title"] for row in ledger}), 68)
        self.assertEqual([(row["card_id"], row["challenger_id"]) for row in ledger
                          if row["kind"] != "historical_starter"], [(100901, 1008)])
        lines = []
        for (cid, rival), evidence in historical.items():
            with self.subTest(legend=cid, challenger=rival):
                self.assertEqual(config[cid]["race_name"], evidence["race"])
                card = rival * 100 + 1
                # Use a second variant too, so matching is character-based.
                for variant in (card, card + 1):
                    with mock.patch("Game.race_dialogue.load_raw_trainee_cards", return_value={variant: {"char_id": rival}}), mock.patch(
                        "Game.race_result_dialogue.load_raw_trainee_cards", return_value={variant: {"char_id": rival}}
                    ):
                        encounter = legend_encounter(config[cid], variant)
                        self.assertEqual(encounter["title"]["key"], evidence["title_key"])
                        self.assertEqual(encounter["title"]["display_name"], evidence["title"])
                        self.assertIn(evidence["character"], encounter["title"]["unlock_requirement"])
                        intro = encounter["dialogue"]
                        self.assertEqual(intro[0][0], evidence["character"])
                        winner = legend_result_dialogue(config[cid], variant, True)[0]
                        loser = legend_result_dialogue(config[cid], variant, False)[0]
                        self.assertEqual(winner[0], intro[1][0])
                        self.assertEqual(loser[0], intro[0][0])
                        if variant == card:
                            lines.extend([intro[0][1], intro[1][1], winner[1], loser[1]])
        self.assertEqual(len(lines), len(set(lines)))
        self.assertTrue(all(0 < len(line) <= 250 for line in lines))

    def test_changed_title_labels_preserve_legacy_identity(self):
        from Game.titles import _current_title_metadata
        from Game.legend_matchup_content import LEGACY_TITLE_NAMES, TITLE_METADATA_BY_KEY
        for key, old in LEGACY_TITLE_NAMES.items():
            saved = {"title_key": key, "display_name": old,
                     "image_filename": f"{old}.png", "unlocked_at": "2026-07-24",
                     "unlock_requirement": "old requirement"}
            current = _current_title_metadata(saved)
            self.assertEqual(current["title_key"], key)
            self.assertEqual(current["unlocked_at"], saved["unlocked_at"])
            self.assertEqual(current["display_name"], TITLE_METADATA_BY_KEY[key][0])
            self.assertEqual(current["image_filename"], current["display_name"] + ".png")
            self.assertEqual(saved["display_name"], old)

    def test_all_historical_raid_combinations_and_outcome_speakers(self):
        import itertools
        ids = {1006, 1021, 1040}
        expected = {frozenset(combination) for n in range(1, 4)
                    for combination in itertools.combinations(ids, n)}
        self.assertEqual({frozenset(row["required_char_ids"])
                          for row in RAID_ENCOUNTERS["obey_your_master"]}, expected)
        self.assertEqual([row["required_char_ids"] for row in RAID_ENCOUNTERS["dicta_striker"]], [{1070}])
        names = {1006: "Oguri Cap", 1021: "Tamamo Cross", 1040: "Gold City", 1070: "Sirius Symboli"}
        cards = {cid * 100 + 1: {"char_id": cid} for cid in (*names, 1001)}
        with mock.patch("Game.race_dialogue.load_raw_trainee_cards", return_value=cards):
            for group in expected:
                boss = {"boss_id": "obey_your_master"}
                encounter = raid_encounter(boss, [cid * 100 + 1 for cid in group])
                self.assertEqual(encounter["required_char_ids"], group)
                self.assertTrue({names[cid] for cid in group}.issubset({line[0] for line in encounter["dialogue"]}))
                for cid in group:
                    won = raid_result_dialogue(boss, True, encounter, cid * 100 + 1)
                    self.assertEqual(won[0][0], "Obey Your Master")
                    self.assertEqual(won[1][0], names[cid])
                lost = raid_result_dialogue(boss, False, encounter)
                self.assertTrue({names[cid] for cid in group}.issubset({line[0] for line in lost}))
                outsider = raid_result_dialogue(boss, True, encounter, 100101)
                self.assertEqual([line[0] for line in outsider], ["Obey Your Master"])

    def test_every_outfit_has_verified_race_selection_evidence(self):
        p = Path(__file__).resolve().parents[1] / "docs" / "legend_race_selection_sources.json"
        evidence = {row["card_id"]: row for row in json.loads(p.read_text(encoding="utf-8"))}
        config = configured_legends()
        self.assertEqual(set(evidence), set(config))
        self.assertEqual(len(evidence), 97)
        self.assertEqual(sum(x["place"] == "1" for x in evidence.values()), 92)
        for cid, row in evidence.items():
            with self.subTest(card_id=cid):
                self.assertEqual(row["race"], config[cid]["race_name"])
                self.assertEqual(row["distance"], config[cid]["distance_meters"])
                self.assertEqual(row["venue"], config[cid]["venue"])
                self.assertEqual(row["surface"], config[cid]["surface"])
                self.assertTrue(row["source"].startswith("https://"))
                self.assertTrue(row["skill_source"].startswith("https://gametora.com/"))
                self.assertTrue(row["unique_conditions"])
                self.assertTrue(row["evolution_requirements"])
