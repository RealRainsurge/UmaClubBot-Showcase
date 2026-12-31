import json
import tempfile
import unittest
from pathlib import Path

from Game import database
from Game.club_state import (
    claim_report_delivery,
    complete_report_delivery,
    load_historical_months,
    load_members,
    load_monthly_discipline,
    load_monthly_reports,
    load_weekly_reports,
    load_weekly_results,
    save_members,
    save_report,
    save_weekly_results,
    load_finalized_month_keys,
    snapshot_is_finalized,
    upsert_snapshot,
)
from Game.legacy_club_import import (
    import_legacy_state,
    require_legacy_state_imported,
)
from club.monthly_report import generate_monthly_report


class Phase4ClubStateTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.previous_database_path = database.DATABASE_PATH
        database.DATABASE_PATH = str(self.root / "game_data.db")
        database.initialize_database()
        now = "2026-08-10T00:00:00+00:00"
        with database.database_connection() as connection:
            connection.execute(
                """
                UPDATE clubs
                SET club_name = 'Club One', circle_id = 'circle-1',
                    status = 'active', updated_at = ?
                WHERE club_id = 1
                """,
                (now,),
            )
            self.club_two = connection.execute(
                """
                INSERT INTO clubs (
                    circle_id, club_name, status, created_at, updated_at
                ) VALUES ('circle-2', 'Club Two', 'active', ?, ?)
                """,
                (now, now),
            ).lastrowid

    def tearDown(self):
        database.DATABASE_PATH = self.previous_database_path
        self.temp_dir.cleanup()

    def test_overlapping_names_and_viewer_ids_are_club_scoped(self):
        member_one = {"name": "Shared Name", "status": "active", "excused": True}
        member_two = {"name": "Shared Name", "status": "active", "excused": False}
        save_members(1, {"viewer": member_one})
        save_members(self.club_two, {"viewer": member_two})
        self.assertTrue(load_members(1)["viewer"]["excused"])
        self.assertFalse(load_members(self.club_two)["viewer"]["excused"])

        save_weekly_results(1, {"2026-08": {"week1": {"viewer": {"fans": 10}}}})
        save_weekly_results(
            self.club_two,
            {"2026-08": {"week1": {"viewer": {"fans": 20}}}},
        )
        self.assertEqual(
            load_weekly_results(1)["2026-08"]["week1"]["viewer"]["fans"],
            10,
        )
        self.assertEqual(
            load_weekly_results(self.club_two)["2026-08"]["week1"]["viewer"]["fans"],
            20,
        )

        upsert_snapshot(
            1,
            "2026-07",
            {"members": [{"viewer_id": "viewer", "eligible": True}]},
            snapshot_type="historical_final",
            finalized=True,
        )
        upsert_snapshot(
            self.club_two,
            "2026-07",
            {"members": [{"viewer_id": "viewer", "eligible": False}]},
            snapshot_type="historical_final",
            finalized=True,
        )
        self.assertTrue(
            load_historical_months(1)["2026-07"]["members"][0]["eligible"]
        )
        self.assertFalse(
            load_historical_months(self.club_two)["2026-07"]["members"][0][
                "eligible"
            ]
        )

    def test_finalized_month_keys_are_distinct_and_club_scoped(self):
        upsert_snapshot(1, "2026-07", {"value": 1}, snapshot_type="historical_final", finalized=True)
        upsert_snapshot(1, "2026-07", {"value": 2}, snapshot_type="manual_repair", finalized=True)
        upsert_snapshot(1, "2026-08", {"value": 3}, snapshot_type="current")
        upsert_snapshot(self.club_two, "2026-06", {"value": 4}, snapshot_type="historical_final", finalized=True)
        self.assertEqual(load_finalized_month_keys(1), {"2026-07"})
        self.assertEqual(load_finalized_month_keys(self.club_two), {"2026-06"})

    def test_finalized_snapshot_is_immutable_but_manual_repair_wins(self):
        upsert_snapshot(
            1,
            "2026-07",
            {"value": "final"},
            snapshot_type="historical_final",
            finalized=True,
        )
        upsert_snapshot(
            1,
            "2026-07",
            {"value": "overwritten"},
            snapshot_type="historical_final",
            finalized=True,
        )
        self.assertTrue(snapshot_is_finalized(1, "2026-07"))
        self.assertEqual(load_historical_months(1)["2026-07"]["value"], "final")
        upsert_snapshot(
            1,
            "2026-07",
            {"value": "audited repair"},
            snapshot_type="manual_repair",
            finalized=True,
        )
        self.assertEqual(
            load_historical_months(1)["2026-07"]["value"],
            "audited repair",
        )

    def test_completed_week_state_cannot_be_rewritten(self):
        save_weekly_results(
            1,
            {"2026-08": {"week1": {"viewer": {"status": "PASS"}}}},
        )
        save_weekly_results(
            1,
            {"2026-08": {"week1": {"viewer": {"status": "STRIKE"}}}},
        )
        self.assertEqual(
            load_weekly_results(1)["2026-08"]["week1"]["viewer"]["status"],
            "PASS",
        )

    def test_monthly_report_uses_period_snapshot_name_not_current_roster(self):
        report = generate_monthly_report(
            "2026-07",
            {"2026-07": {}},
            {},
            {"viewer": {"name": "Current Name"}},
            {},
            {"2026-07": {"rank": 200}},
            {
                "members": [
                    {"viewer_id": "viewer", "trainer_name": "Period Name"}
                ]
            },
            {},
        )
        self.assertEqual(
            report["economy_members"],
            [{"viewer_id": "viewer", "name": "Period Name"}],
        )

    def test_pending_reports_exclude_delivered_reports_and_other_clubs(self):
        save_report(1, "2026-07-week1", "weekly", "2026-07", {"x": 1})
        save_report(1, "2026-07-week2", "weekly", "2026-07", {"x": 2})
        save_report(1, "monthly-2026-07", "monthly", "2026-07", {"x": 3})
        save_report(self.club_two, "2026-07-week2", "weekly", "2026-07", {"x": 4})
        for key in ("2026-07-week1", "monthly-2026-07"):
            token = claim_report_delivery(1, key)
            self.assertTrue(complete_report_delivery(1, key, token, 100, 200))
        self.assertEqual(load_weekly_reports(1, pending_only=True), {"2026-07-week2": {"x": 2}})
        self.assertEqual(load_monthly_reports(1, pending_only=True), {})
        self.assertEqual(len(load_weekly_reports(1)), 2)
        self.assertEqual(load_weekly_reports(self.club_two, pending_only=True), {"2026-07-week2": {"x": 4}})

    def test_only_one_worker_can_claim_a_report(self):
        save_report(1, "2026-08-week1", "weekly", "2026-08", {"ok": True})
        first = claim_report_delivery(1, "2026-08-week1")
        second = claim_report_delivery(1, "2026-08-week1")
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertTrue(
            complete_report_delivery(
                1,
                "2026-08-week1",
                first,
                "channel",
                "message",
            )
        )
        self.assertIsNone(claim_report_delivery(1, "2026-08-week1"))

    def test_legacy_import_is_complete_and_idempotent(self):
        (self.root / "Historical Data").mkdir()
        (self.root / "members.json").write_text(
            json.dumps({"viewer": {"name": "Trainer", "status": "veteran"}}),
            encoding="utf-8",
        )
        (self.root / "weekly_results.json").write_text(
            json.dumps({"2026-08": {"week1": {"viewer": {"fans": 12}}}}),
            encoding="utf-8",
        )
        (self.root / "Historical Data" / "2026-08.json").write_text(
            json.dumps(
                {
                    "circle": {"monthly_rank": 12},
                    "members": [
                        {
                            "viewer_id": "viewer",
                            "last_updated": "2026-08-10T00:00:00Z",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        preview = import_legacy_state(self.root, 1, dry_run=True)
        self.assertEqual(preview["pending"], 3)
        applied = import_legacy_state(self.root, 1, dry_run=False)
        self.assertEqual(len(applied["imported"]), 3)
        self.assertEqual(import_legacy_state(self.root, 1, dry_run=False)["pending"], 0)
        require_legacy_state_imported(self.root, 1)
        self.assertEqual(load_members(1)["viewer"]["name"], "Trainer")
        self.assertEqual(
            load_weekly_results(1)["2026-08"]["week1"]["viewer"]["fans"],
            12,
        )

    def test_legacy_delivery_discipline_and_membership_state_are_preserved(self):
        (self.root / "members.json").write_text(
            json.dumps({"viewer": {"name": "Trainer", "status": "veteran"}}),
            encoding="utf-8",
        )
        (self.root / "member_status_state.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "initialized": True,
                    "members": {
                        "viewer": {
                            "name": "Trainer",
                            "active": True,
                            "has_left": True,
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        (self.root / "weekly_reports.json").write_text(
            json.dumps({"2026-08-week1": {"passes": 20}}),
            encoding="utf-8",
        )
        (self.root / "posted_reports.json").write_text(
            json.dumps({"2026-08-week1": True}),
            encoding="utf-8",
        )
        (self.root / "monthly_strike_history.json").write_text(
            json.dumps({"2026-07": 6}),
            encoding="utf-8",
        )

        applied = import_legacy_state(self.root, 1, dry_run=False)
        self.assertEqual(len(applied["imported"]), 5)
        self.assertIsNone(claim_report_delivery(1, "2026-08-week1"))
        self.assertEqual(load_monthly_discipline(1), {"2026-07": 6})

        with database.database_connection() as connection:
            memberships = connection.execute(
                """
                SELECT left_at FROM club_memberships
                WHERE club_id = 1 AND viewer_id = 'viewer'
                ORDER BY membership_id
                """
            ).fetchall()
            event_count = connection.execute(
                "SELECT COUNT(*) AS count FROM club_membership_events WHERE club_id = 1"
            ).fetchone()["count"]
        self.assertEqual(len(memberships), 2)
        self.assertIsNotNone(memberships[0]["left_at"])
        self.assertIsNone(memberships[1]["left_at"])
        self.assertEqual(event_count, 0)


if __name__ == "__main__":
    unittest.main()
