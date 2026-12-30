"""Account recovery must preserve equipped builds and all durable game progress."""
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from Game import accounts, attempt_reservations, database, economy, linking
from Game import displayed_support_cards as shown, titles, support_decks


def check_account_recovery(test, old):
    new, developed = old + 1, old + 2
    viewer = f"synthetic-recovery-{old}"
    card, owned, borrowed = 990101, 990102, 990103
    for uid in (old, new, developed):
        accounts.create_player(uid, "Synthetic recovery")
    now = database.utc_now_string()
    try:
        linking.link_player_identity(old, viewer)
        with database.database_connection() as conn:
            conn.execute("INSERT INTO trainee_inventory(user_id,card_id,copies_owned,duplicates_spent,current_stars,base_stars,first_obtained_at,updated_at) VALUES(?,?,1,0,3,3,?,?)", (old,card,now,now))
            conn.execute("INSERT INTO support_inventory(user_id,support_id,copies_owned,crystal_uncaps_used,first_obtained_at,updated_at) VALUES(?,?,5,0,?,?)", (old,owned,now,now))
            conn.execute("UPDATE teams SET trainee_card_id=?,cached_speed=125 WHERE user_id=? AND slot_number=1",(card,old))
            conn.execute("UPDATE support_decks SET support_id=?,limit_break=4 WHERE user_id=? AND team_slot=1 AND deck_slot=1",(owned,old))
            conn.execute("INSERT INTO pal_support_allocations(user_id,team_slot,deck_slot,support_id,speed,stamina,power,guts,wit,updated_at) VALUES(?,1,1,?,10,0,0,0,0,?)",(old,owned,now))
            conn.execute("INSERT INTO trainee_held_items(user_id,card_id,item_key,item_data,equipped_at,slot_number) VALUES(?,?,?,?,?,1)",(old,card,"synthetic-item",None,now))
            conn.execute("INSERT INTO raid_first_clears(user_id,boss_id,cleared_at) VALUES(?,?,?)",(old,"synthetic-boss",now))
            conn.execute("INSERT INTO raid_attempts(user_id,raid_date,attempts_used) VALUES(?,?,1)",(old,"2026-01-01"))
            conn.execute("INSERT INTO fish_inventory(user_id,fish_key,quantity,lifetime_caught,updated_at) VALUES(?,?,2,4,?)",(old,"synthetic-fish",now))
            conn.execute("INSERT INTO fishing_stats(user_id,total_fish_caught,perfect_casts,updated_at) VALUES(?,4,1,?)",(old,now))
            conn.execute("INSERT INTO daily_legend_progress(user_id,legend_date,attempts_used,cleared,reward_claimed,updated_at) VALUES(?, ?,1,1,1,?)",(old,"2026-01-01",now))
        titles.grant_title(old,"synthetic-recovery-title","Synthetic Recovery")
        titles.grant_title(developed,"synthetic-existing-title","Existing progress")
        economy.add_carats(old,1234,"synthetic recovery")
        lookup = {borrowed:{"display_name":"Borrowed","type":"speed","rarity":3}}
        with mock.patch.object(shown,"build_support_name_lookup",return_value=lookup), mock.patch.object(shown,"_cache_affected_teams"):
            shown.sync_displayed_support_card(old,viewer,borrowed,4)
        with database.database_connection() as conn:
            conn.execute("UPDATE support_decks SET support_id=?,limit_break=4 WHERE user_id=? AND team_slot=1 AND deck_slot=2",(borrowed,old))
        linking.unlink_player_identity(old,expected_viewer_id=viewer)
        test.assertIsNone(shown.get_displayed_support_card(old))
        test.assertEqual(support_decks.get_effective_support_copies(old,borrowed),0)
        deck = support_decks.get_support_deck(old,1)
        test.assertEqual(deck[0]["support_id"],owned)
        test.assertIsNone(deck[1]["support_id"])
        with test.assertRaisesRegex(ValueError,"already has game progress"):
            linking.link_player_identity(developed,viewer)
        sid=f"synthetic-recovery-attempt-{old}"
        attempt_reservations.reserve_attempts(mode="legend",session_id=sid,user_ids=[old],attempt_date="2026-01-02")
        with test.assertRaisesRegex(ValueError,"Finish or cancel"):
            linking.link_player_identity(new,viewer)
        test.assertEqual(economy.get_balance(old),1234)
        attempt_reservations.refund_attempt_session(mode="legend",session_id=sid)
        from Game import scenario_notices
        with database.database_connection() as conn:
            notice_id=scenario_notices.create_notice(conn,old,None,[])
        scenario_notices.claim_undelivered_notices()
        scenario_notices.record_delivery_result(notice_id,old,"sent")
        linking.link_player_identity(new,viewer)
        test.assertFalse(scenario_notices.acknowledge_notice(notice_id,old))
        test.assertEqual(scenario_notices.pending_notice(new)["notice_id"],notice_id)
        test.assertEqual(scenario_notices.claim_undelivered_notices()[0]["user_id"],new)
        test.assertTrue(scenario_notices.acknowledge_notice(notice_id,new))
        test.assertIsNone(accounts.get_player(old))
        test.assertEqual(accounts.get_player(new)["club_viewer_id"],viewer)
        test.assertEqual(economy.get_balance(new),1234)
        test.assertEqual(support_decks.get_support_deck(new,1)[0]["support_id"],owned)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT trainee_card_id FROM teams WHERE user_id=? AND slot_number=1",(new,)).fetchone()[0],card)
            for table in ("pal_support_allocations","trainee_held_items","player_titles","raid_first_clears",
                          "raid_attempts","fish_inventory","fishing_stats","daily_legend_progress","carat_transactions"):
                test.assertGreater(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id=?",(new,)).fetchone()[0],0,table)
                test.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id=?",(old,)).fetchone()[0],0,table)
        value={"user_id":old,"nested":[{"user_id":old*10},{"user_id":str(old)}]}
        test.assertEqual(linking._replace_snapshot_identity(value,old,new),
                         {"user_id":new,"nested":[{"user_id":old*10},{"user_id":str(new)}]})
    finally:
        with database.database_connection() as conn:
            for table in ("active_attempt_reservations","pal_support_allocations","trainee_held_items",
                          "player_titles","equipped_titles","raid_first_clears","raid_attempts"):
                conn.execute(f"DELETE FROM {table} WHERE user_id IN (?,?,?)",(old,new,developed))
            conn.execute("DELETE FROM players WHERE user_id IN (?,?,?)",(old,new,developed))


class AccountRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch=mock.patch.multiple(database,DATABASE_ENGINE="sqlite",
                                  DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_account_recovery_preserves_progress(self):
        check_account_recovery(self,998)
