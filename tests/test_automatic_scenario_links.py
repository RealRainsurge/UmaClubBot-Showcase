"""Global auto-selection, provider validation, and durable deck reconciliation."""

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from gacha import gacha_import
from Game import accounts, database, scenario_catalogue, scenario_links, stats, scenario_notices, attempt_reservations, challenges
from test_atomic_carats import _concurrently


def instant(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def scenario(sid, name, released, characters):
    return {
        "id": sid, "name_en": name,
        "start_en": int(instant(released).timestamp()) if released else None,
        "scenario_linked_characters": [
            {"char_id": char_id} if not isinstance(char_id, dict) else char_id
            for char_id in characters
        ],
    }


def support(sid, char_id, released, kind="speed"):
    return {"support_id": sid, "char_id": char_id, "release_en": released,
            "release": "2021-02-24", "type":kind, "char_name":f"Support {sid}"}


def fixture():
    scenarios = [
        scenario(4, "Old", "2026-01-01", [11, 12]),
        scenario(3, "New", "2026-02-01T22:00:00", [12, 13, {"char_id": 14, "unreleased_servers": ["en"]}]),
        scenario(6, "Future", "2027-01-01", [14]),
        scenario(99, "JP only", None, [15]),
    ]
    cards = [
        support(990121, 11, "2025-01-01", "friend"),
        support(990122, 12, "2025-01-01", "group"),
        support(990123, 13, "2026-01-01"),
        support(990124, 14, "2025-01-01"),
        support(990125, 13, "2026-02-01", "group"),  # alternate released variant
        support(990126, 13, None),          # not released in Global
        support(990127, 13, "2027-01-01"),  # announced for future
    ]
    return scenarios, cards


class ScenarioCatalogueTests(unittest.TestCase):
    def test_exact_global_start_and_all_released_support_variants(self):
        data = scenario_catalogue.normalize_catalogue(*fixture())
        before = scenario_catalogue.select_global_scenario(data, instant("2026-02-01T21:59:59"))
        after = scenario_catalogue.select_global_scenario(data, instant("2026-02-01T22:00:00"))
        self.assertEqual((before.scenario_id, before.card_ids), (4, {990121,990122}))
        # Lower ID wins by actual Global date. Future/JP-only scenarios and
        # unavailable link characters or card variants are excluded.
        self.assertEqual((after.scenario_id, after.card_ids), (3, {990122,990123,990125}))
        later = scenario_catalogue.select_global_scenario(data, instant("2026-12-30"))
        self.assertEqual(later.signature, after.signature)

    def test_empty_link_scenario_is_valid_but_missing_or_malformed_data_is_not(self):
        scenarios, cards = fixture()
        scenarios.append(scenario(7, "No links", "2026-03-01", []))
        data = scenario_catalogue.normalize_catalogue(scenarios, cards)
        self.assertEqual(scenario_catalogue.select_global_scenario(data, instant("2026-04-01")).card_ids, set())
        for malformed in ([{"id": 1, "name_en": "Missing links"}], [], [None]):
            with self.subTest(malformed=malformed):
                with self.assertRaises(scenario_catalogue.ScenarioCatalogueError):
                    scenario_catalogue.normalize_catalogue(malformed, cards)
        bad = cards + [support(990121, 99, "2025-01-01")]
        with self.assertRaisesRegex(scenario_catalogue.ScenarioCatalogueError, "Duplicate"):
            scenario_catalogue.normalize_catalogue(scenarios, bad)
        with self.assertRaises(scenario_catalogue.ScenarioCatalogueError):
            scenario_catalogue.normalize_catalogue(scenarios, [support(1, 2, "not-a-date")])
        with self.assertRaisesRegex(scenario_catalogue.ScenarioCatalogueError, "No released"):
            scenario_catalogue.select_global_scenario(data, instant("2025-01-01"))
        missing_join = scenario_catalogue.normalize_catalogue(
            [scenario(1, "Broken join", "2026-01-01", [999])], cards,
        )
        with self.assertRaisesRegex(scenario_catalogue.ScenarioCatalogueError, "No support-card"):
            scenario_catalogue.select_global_scenario(missing_join, instant("2026-04-01"))

    def test_grandmasters_group_support_mapping(self):
        scenarios = [scenario(5, "Grandmasters", "2026-12-01T22:00:00", [9040])]
        cards = [support(30137, 9040, "2026-12-01"), support(30140, 1003, "2026-12-27")]
        picked = scenario_catalogue.select_global_scenario(
            scenario_catalogue.normalize_catalogue(scenarios, cards), instant("2026-12-30"),
        )
        self.assertEqual(picked.card_ids, {30137})

    def test_provider_refresh_is_atomic_and_uses_exact_top_level_dataset(self):
        scenarios, cards = fixture()
        manifest = {"scenarios": "aabbccdd", "static":{"scenarios":"abcdef12"},
                    "support-cards":"12345678"}
        with tempfile.TemporaryDirectory() as tmp:
            session = mock.Mock()
            session.get.return_value.json.return_value = scenarios
            scenario_catalogue.fetch_catalogue(session, manifest, tmp, support_cards=cards)
            session.get.assert_called_once_with(
                "https://gametora.com/data/umamusume/scenarios.aabbccdd.json", timeout=30,
            )
            path=Path(tmp)/scenario_catalogue.FILENAME
            before=path.read_bytes()
            session.get.return_value.json.return_value = [{"id": 1}]
            with self.assertRaises(scenario_catalogue.ScenarioCatalogueError):
                scenario_catalogue.fetch_catalogue(session, manifest, tmp, support_cards=cards)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])
            malformed_manifest = {"static": {"scenarios": "abcdef12"}, "support-cards":"12345678"}
            with self.assertRaises(scenario_catalogue.ScenarioCatalogueError):
                scenario_catalogue.fetch_catalogue(session, malformed_manifest, tmp, support_cards=cards)

    def test_gacha_refresh_reuses_support_download(self):
        scenarios, cards = fixture()
        manifest = {"scenarios":"aabbccdd","support-cards":"12345678"}
        urls = {name:f"https://example.test/{name}" for name in gacha_import.DATASETS}
        urls["support-cards"] = "https://gametora.com/data/umamusume/support-cards.12345678.json"
        session = mock.MagicMock()
        messages = {
            gacha_import.MANIFEST_URL: manifest,
            **{url:[{"id":1}] for url in urls.values()},
            urls["support-cards"]: cards,
            "https://gametora.com/data/umamusume/scenarios.aabbccdd.json": scenarios,
        }
        def response(url, **kwargs):
            result = mock.Mock()
            result.json.return_value = messages[url]
            return result
        session.__enter__.return_value.get.side_effect = response
        with tempfile.TemporaryDirectory() as tmp, (
            mock.patch.object(gacha_import,"GACHA_DATA_DIR",tmp)
        ), mock.patch.object(gacha_import,"discover_dataset_urls",return_value=urls), mock.patch.object(
            gacha_import.requests,"Session",return_value=session
        ):
            gacha_import.update_gacha_data()
            self.assertTrue((Path(tmp)/scenario_catalogue.FILENAME).is_file())
            visited=[call.args[0] for call in session.__enter__.return_value.get.call_args_list]
            self.assertEqual(visited.count(urls["support-cards"]),1)
            self.assertEqual(visited.count("https://gametora.com/data/umamusume/scenarios.aabbccdd.json"),1)


def check_automatic_reconciliation(test, user_id):
    accounts.create_player(user_id, "Synthetic scenario fixture")
    key = scenario_links.SCENARIO_LINK_STATE_KEY
    now = database.utc_now_string()
    with database.database_connection() as conn:
        previous = conn.execute("SELECT value FROM game_metadata WHERE key=?", (key,)).fetchone()
        conn.execute("DELETE FROM game_metadata WHERE key=?", (key,))
    try:
        with database.database_connection() as conn:
            for slot, sid in enumerate((990121,990122,990123,990124,990125), 1):
                conn.execute("INSERT INTO support_inventory(user_id,support_id,copies_owned,crystal_uncaps_used,first_obtained_at,updated_at) VALUES(?,?,5,0,?,?)",(user_id,sid,now,now))
                conn.execute("UPDATE support_decks SET support_id=?,limit_break=4 WHERE user_id=? AND team_slot=1 AND deck_slot=?",(sid,user_id,slot))
                if slot in (1,2,5):
                    conn.execute("INSERT INTO pal_support_allocations(user_id,team_slot,deck_slot,support_id,speed,stamina,power,guts,wit,updated_at) VALUES(?,1,?,?,10,0,0,0,0,?)",(user_id,slot,sid,now))
        def decks():
            with database.database_connection() as conn:
                rows=conn.execute("SELECT deck_slot,support_id FROM support_decks WHERE user_id=? AND team_slot=1 AND deck_slot<=5 ORDER BY deck_slot",(user_id,)).fetchall()
                return [r["support_id"] for r in rows]
        def allocations():
            with database.database_connection() as conn:
                rows=conn.execute("SELECT deck_slot FROM pal_support_allocations WHERE user_id=? ORDER BY deck_slot",(user_id,)).fetchall()
                return [r["deck_slot"] for r in rows]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            config=root/"config.json"
            config.write_text(json.dumps({"mode":"auto","support_card_ids":[990121,990122]}),encoding="utf-8")
            catalog=root/scenario_catalogue.FILENAME
            data=scenario_catalogue.normalize_catalogue(*fixture())
            catalog.write_text(json.dumps(data),encoding="utf-8")
            clock=[instant("2026-01-20")]
            select=scenario_catalogue.select_global_scenario
            with (
                mock.patch.object(gacha_import,"GACHA_DATA_DIR",tmp),
                mock.patch.object(scenario_links,"SCENARIO_LINK_PATH",config),
                mock.patch.object(scenario_links,"SCENARIO_STATE_PATH",root/"absent-legacy.json"),
                mock.patch.object(scenario_links,"_ACTIVE_AUTO_IDS",None),
                mock.patch.object(scenario_links,"select_global_scenario",side_effect=lambda d:select(d,clock[0])),
                mock.patch.object(stats,"cache_uma_stats") as refreshed,
            ):
                baseline=scenario_links.sync_scenario_link_changes()
                test.assertTrue(baseline["initialized"])
                test.assertEqual(decks(), [990121,990122,990123,990124,990125])
                test.assertEqual(scenario_links.load_scenario_linked_cards(), {990121,990122})
                old_revision=scenario_notices.current_scenario_revision()
                clock[0]=instant("2026-02-01T22:00:00")
                with mock.patch.object(scenario_links,"create_notice",side_effect=RuntimeError("injected notice write failure")):
                    with test.assertRaisesRegex(RuntimeError,"injected"):
                        scenario_links.sync_scenario_link_changes()
                test.assertEqual(decks(), [990121,990122,990123,990124,990125])
                test.assertEqual(allocations(), [1,2,5])
                test.assertEqual(scenario_links.load_scenario_linked_cards(),{990121,990122})
                test.assertIsNone(scenario_notices.pending_notice(user_id))
                changed=scenario_links.sync_scenario_link_changes()
                test.assertEqual(changed["scenario"]["id"],3)
                test.assertEqual(changed["changed_card_ids"], [990121,990123,990125])
                test.assertEqual(changed["unequipped_instances"],2)
                test.assertEqual(changed["retained_instances"],1)
                test.assertEqual(changed["notified_users"],1)
                pending=scenario_notices.pending_notice(user_id)
                test.assertIsNotNone(pending)
                test.assertEqual({c["support_id"]:c["unequipped"] for c in pending["payload"]["changes"]},
                                 {990121:True,990123:False,990125:True})
                with test.assertRaisesRegex(ValueError,"scenario-link change"):
                    scenario_notices.require_race_acknowledgements([user_id])
                with test.assertRaisesRegex(ValueError,"scenario-link change"):
                    attempt_reservations.reserve_attempts(mode="legend",session_id="blocked",user_ids=[user_id],attempt_date="2026-02-01")
                with database.database_connection() as conn:
                    with test.assertRaisesRegex(ValueError,"scenario-link change"):
                        challenges.lock_available_challenge_players(conn,user_id,user_id)
                    test.assertIsNone(conn.execute("SELECT 1 FROM active_attempt_reservations WHERE session_id='blocked'").fetchone())
                with test.assertRaisesRegex(ValueError,"fresh race preview"):
                    scenario_notices.require_current_scenario_revision(old_revision)
                deliveries=_concurrently(lambda _:scenario_notices.claim_undelivered_notices())
                delivered=[row for batch in deliveries for row in batch]
                test.assertEqual([row["notice_id"] for row in delivered],[pending["notice_id"]])
                test.assertEqual(scenario_notices.claim_undelivered_notices(),[])
                scenario_notices.record_delivery_result(pending["notice_id"],user_id,"unavailable")
                test.assertFalse(scenario_notices.acknowledge_notice(pending["notice_id"],user_id+1))
                scenario_notices.require_race_acknowledgements([user_id+1])
                with database.database_connection() as conn:
                    later_notice=scenario_notices.create_notice(conn,user_id,None,[])
                test.assertTrue(scenario_notices.acknowledge_notice(pending["notice_id"],user_id))
                # An old button does not acknowledge a subsequent revision.
                with test.assertRaisesRegex(ValueError,"scenario-link change"):
                    scenario_notices.require_race_acknowledgements([user_id])
                test.assertTrue(scenario_notices.acknowledge_notice(later_notice,user_id))
                scenario_notices.require_race_acknowledgements([user_id])
                attempt_reservations.reserve_attempts(mode="legend",session_id="allowed",user_ids=[user_id],attempt_date="2026-02-01")
                test.assertEqual(attempt_reservations.refund_attempt_session(mode="legend",session_id="allowed"),1)
                test.assertEqual(decks(), [None,990122,990123,990124,None])
                test.assertEqual(allocations(), [2])
                refreshed.assert_called_once_with(user_id,1)
                test.assertEqual(scenario_links.load_scenario_linked_cards(), {990122,990123,990125})
                repeat=scenario_links.sync_scenario_link_changes()
                test.assertFalse(repeat["source_changed"])
                test.assertEqual(repeat["unequipped_instances"],0)
                # On provider failure after restart, recover persisted IDs,
                # not the old manual fallback, and never alter decks.
                scenario_links._ACTIVE_AUTO_IDS=None
                catalog.write_text("{broken",encoding="utf-8")
                failed=scenario_links.sync_scenario_link_changes()
                test.assertIsNotNone(failed["configuration_error"])
                test.assertEqual(scenario_links.load_scenario_linked_cards(), {990122,990123,990125})
                test.assertEqual(decks(), [None,990122,990123,990124,None])
                stale_scenarios,cards=fixture()
                stale=scenario_catalogue.normalize_catalogue(stale_scenarios[:1],cards)
                catalog.write_text(json.dumps(stale),encoding="utf-8")
                stale_result=scenario_links.sync_scenario_link_changes()
                test.assertIn("Stale", stale_result["configuration_error"])
                test.assertEqual(scenario_links.load_scenario_linked_cards(), {990122,990123,990125})
                # A truncated same-scenario support list cannot silently
                # remove a previously linked owned card.
                incomplete=scenario_catalogue.normalize_catalogue(*(
                    fixture()[0], [c for c in fixture()[1] if c["support_id"]!=990123]
                ))
                catalog.write_text(json.dumps(incomplete),encoding="utf-8")
                lost=scenario_links.sync_scenario_link_changes()
                test.assertIn("missing",lost["configuration_error"])
                test.assertEqual(decks(), [None,990122,990123,990124,None])
                test.assertEqual(allocations(), [2])
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM pal_support_allocations WHERE user_id=?",(user_id,))
            conn.execute("DELETE FROM players WHERE user_id=?",(user_id,))
            conn.execute("DELETE FROM game_metadata WHERE key=?",(key,))
            if previous is not None:
                conn.execute("INSERT INTO game_metadata(key,value) VALUES(?,?)",(key,previous["value"]))


class AutomaticScenarioDatabaseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch=mock.patch.multiple(database,DATABASE_ENGINE="sqlite",
                                  DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_automatic_reconciliation_preserves_baseline_and_reset_rules(self):
        check_automatic_reconciliation(self, 1005)
