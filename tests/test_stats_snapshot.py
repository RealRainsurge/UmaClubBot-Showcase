"""Race stat calculation reads a consistent snapshot, without N+1 connections."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import accounts, database, stats, held_items, pal_allocations, support_decks


def check_snapshot(test, user_id):
    accounts.create_player(user_id,"Synthetic stat fixture")
    now=database.utc_now_string()
    card=995001
    supports=(995002,995003,995004,995005)
    try:
        with database.database_connection() as conn:
            conn.execute("INSERT INTO trainee_inventory(user_id,card_id,copies_owned,duplicates_spent,"
                         "current_stars,base_stars,first_obtained_at,updated_at) VALUES(?,?,1,0,3,3,?,?)",
                         (user_id,card,now,now))
            conn.execute("UPDATE teams SET trainee_card_id=? WHERE user_id=? AND slot_number=1",(card,user_id))
            for slot,support in enumerate(supports,1):
                conn.execute("INSERT INTO support_inventory(user_id,support_id,copies_owned,crystal_uncaps_used,"
                             "first_obtained_at,updated_at) VALUES(?,?,5,0,?,?)",(user_id,support,now,now))
                conn.execute("UPDATE support_decks SET support_id=?,limit_break=4 "
                             "WHERE user_id=? AND team_slot=1 AND deck_slot=?",(support,user_id,slot))
            conn.execute("INSERT INTO pal_support_allocations(user_id,team_slot,deck_slot,support_id,speed,stamina,power,guts,wit,updated_at) "
                         "VALUES(?,1,1,?,50,20,0,0,0,?)",(user_id,supports[0],now))
            # Stale second slot allocation for a different support must not affect the build.
            conn.execute("INSERT INTO pal_support_allocations(user_id,team_slot,deck_slot,support_id,speed,stamina,power,guts,wit,updated_at) "
                         "VALUES(?,1,2,?,100,100,0,0,0,?)",(user_id,supports[0],now))
            for slot in (1,2):
                conn.execute("INSERT INTO trainee_held_items(user_id,card_id,item_key,item_data,equipped_at,slot_number) "
                             "VALUES(?,?,?,?,?,?)",(user_id,card,held_items.APTITUDE_ITEM_KEY,"turf",now,slot))
        trainee={"card_id":card,"name_en":"Synthetic","base_stats":[100]*5,
                 "five_star_stats":[200]*5,"stat_bonus":[20,0,0,0,0],"aptitude":["G"]*6}
        support_data={
            supports[0]:{"rarity":3,"type":"pal","display_name":"Pal 1"},
            supports[1]:{"rarity":3,"type":"pal","display_name":"Pal 2"},
            supports[2]:{"rarity":3,"type":"speed","display_name":"Speed 1"},
            # fourth support missing from provider cache
        }
        with mock.patch.object(stats,"load_raw_trainee_cards",return_value={card:trainee}), \
             mock.patch.object(stats,"build_support_name_lookup",return_value=support_data), \
             mock.patch.object(stats,"load_scenario_linked_cards",return_value={supports[2]}) as scenarios, \
             mock.patch.object(stats,"database_connection",side_effect=database.database_connection) as connection:
            result=stats.calculate_uma_stats(user_id,1)
        test.assertEqual(connection.call_count,1)
        scenarios.assert_called_once()
        test.assertEqual(len(result["supports"]),3)
        test.assertEqual(result["aptitudes"]["turf"],"E")
        test.assertEqual(result["supports"][0]["effect"]["speed"],60)
        test.assertEqual(result["supports"][0]["effect"]["stamina"],20)
        test.assertEqual(result["supports"][1]["effect"]["speed"],0)
        effect=stats.calculate_support_effect(support_data[supports[2]],4,
                    {"speed":20,"stamina":0,"power":0,"guts":0,"wit":0},
                    supports[2],scenario_linked=True)
        test.assertEqual(result["uncapped_stats"]["speed"],100+60+effect["speed"])
        test.assertEqual(result["display_name"],"Synthetic (Original)")
    finally:
        with database.database_connection() as conn:
            conn.execute("DELETE FROM players WHERE user_id=?",(user_id,))


class StatsSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch=mock.patch.multiple(database,DATABASE_ENGINE="sqlite",
                                  DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_single_snapshot_including_missing_support(self):
        check_snapshot(self,993)


    def test_pal_save_refreshes_only_affected_build(self):
        values = {"speed": 10}
        updated = {"stats": {"speed": 100}}
        with (
            mock.patch.object(pal_allocations, "set_pal_allocation", return_value=values) as save,
            mock.patch.object(stats, "cache_uma_stats", return_value=updated) as refresh,
            mock.patch.object(support_decks, "get_effective_support_copies", return_value=5),
            mock.patch.object(support_decks, "get_allocated_support_copies", return_value=5),
        ):
            result = pal_allocations.save_pal_allocation_for_display(
                user_id=1, team_slot=2, deck_slot=3, support_id=400,
                allocation=values, rarity=3, limit_break=4,
            )
        self.assertEqual(result, (values, updated, 5, 5))
        save.assert_called_once()
        refresh.assert_called_once_with(1, 2)
