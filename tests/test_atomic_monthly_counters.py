"""Permanent monthly counters and the applied marker must commit together."""
import copy
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from Game import database, club_state
from test_atomic_carats import _concurrently
from club import sync as main


AWARDS = {"MVP":{"winner":"a"}, "FMVP":"a", "ROM":"a", "MIP":"b",
          "CPOM":None, "POM":{"winner":"b"}}
MEMBERS = {
    v: {"name":v, "status":"active", "awards":
        {"MVP":0,"FMVP":0,"ROM":False,"MIP":0,"CPOM":0,"POM":0}}
    for v in ("a","b")
}


def check_monthly_counters(test, fixture):
    now=database.utc_now_string()
    with database.database_connection() as conn:
        club=conn.execute("INSERT INTO clubs (circle_id,club_name,status,created_at,updated_at) "
                          "VALUES(?,?,'active',?,?)",(f"counters-{fixture}","Synthetic Club",now,now)).lastrowid
    try:
        club_state.save_members(club, copy.deepcopy(MEMBERS))
        months=("2026-07","2026-08")
        club_state.save_monthly_awards(club,{m:AWARDS for m in months})
        caller=copy.deepcopy(MEMBERS)
        with mock.patch.object(club_state,"_save_members",side_effect=RuntimeError("injected write failure")):
            with test.assertRaisesRegex(RuntimeError,"injected write failure"):
                club_state.apply_monthly_award_counters(club,months[0],AWARDS,caller)
        test.assertFalse(club_state.award_counters_applied(club,months[0]))
        test.assertEqual(caller,MEMBERS)
        test.assertEqual(club_state.load_members(club),MEMBERS)
        def apply(index):
            return club_state.apply_monthly_award_counters(
                club,months[index%2],AWARDS,copy.deepcopy(MEMBERS))
        test.assertEqual(sum(_concurrently(apply)),2)
        for month in months:
            test.assertTrue(club_state.award_counters_applied(club,month))
        persisted=club_state.load_members(club)
        test.assertEqual(persisted["a"]["awards"]["MVP"],2)
        test.assertEqual(persisted["a"]["awards"]["FMVP"],2)
        test.assertTrue(persisted["a"]["awards"]["ROM"])
        test.assertEqual(persisted["b"]["awards"]["MIP"],2)
        test.assertEqual(persisted["b"]["awards"]["POM"],2)
        # A concurrently captured older sync snapshot cannot overwrite counters.
        stale=copy.deepcopy(MEMBERS)
        stale["a"]["name"]="New name"
        club_state.save_members(club,stale,preserve_awards=True)
        test.assertEqual(club_state.load_members(club)["a"]["awards"],persisted["a"]["awards"])
        test.assertEqual(stale["a"]["awards"],persisted["a"]["awards"])
        test.assertEqual(club_state.load_members(club)["a"]["name"],"New name")
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM clubs WHERE club_id=?",(club,))


class MonthlyCounterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch=mock.patch.multiple(database,DATABASE_ENGINE="sqlite",
                                  DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_monthly_counter_atomic(self):
        check_monthly_counters(self,989)

    def test_missing_report_does_not_complete_historical_backfill(self):
        with mock.patch.multiple(main,
            load_onboarding_state=mock.Mock(return_value=None),
            effective_data_date=mock.Mock(return_value=date(2026,8,18)),
            get_history_months=mock.Mock(return_value=[(2026,7),(2026,8)]),
            snapshot_is_finalized=mock.Mock(return_value=True),
            touch_historical_backfill=mock.Mock(),
            calculate_awards=mock.Mock(return_value=AWARDS),
            save_monthly_awards=mock.Mock(),
            generate_monthly_report=mock.Mock(return_value=None),
        ):
            result=main.apply_historical_onboarding_backfill(
                club_id=99,historical_months={"2026-07":{}},members_db=copy.deepcopy(MEMBERS),
                monthly_awards={},monthly_reports={},club_history={},
            )
            self.assertFalse(result["complete"])
            self.assertEqual(result["missing_months"],["2026-07"])
            main.touch_historical_backfill.assert_called_with(99,completed=False)
