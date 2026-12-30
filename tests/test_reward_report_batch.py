import unittest
from unittest.mock import Mock, patch

from Game import monthly_economy, reward_report_processing, weekly_economy


class RewardReportBatchTests(unittest.TestCase):
    def test_batch_prefetch_skips_processed_keys_preserving_order_and_summary(self):
        for name, module, key in (
            ("monthly", monthly_economy, "month_key"),
            ("weekly", weekly_economy, "report_id"),
        ):
            with self.subTest(period=name):
                run = getattr(module, f"process_pending_{name}_economy_rewards")
                with (
                    patch.object(module, "list_processed_reward_report_keys", return_value={
                        f"{name}:a", f"{name}:c"
                    }) as prefetch,
                    patch.object(module, f"process_{name}_report_economy", return_value={
                        "processed": "b"
                    }) as process,
                ):
                    reports = {"c": {}, "b": {"new": True}, "a": {}}
                    summaries = run(reports, club_id=9)
                    expected = getattr(module, f"_{name}_summary")
                    self.assertEqual(summaries, [
                        expected("a", already_processed=True),
                        {"processed": "b"},
                        expected("c", already_processed=True),
                    ])
                    prefetch.assert_called_once_with(9)
                    process.assert_called_once_with(
                        **{key: "b", "report": {"new": True}, "club_id": 9}
                    )

    def test_empty_batch_avoids_database(self):
        for module, name in (
            (monthly_economy, "monthly"), (weekly_economy, "weekly")
        ):
            with self.subTest(period=name):
                with patch.object(module, "list_processed_reward_report_keys") as prefetch:
                    self.assertEqual(
                        getattr(module, f"process_pending_{name}_economy_rewards")({}),
                        [],
                    )
                    prefetch.assert_not_called()

    def test_processed_key_lookup_uses_single_read_only_connection(self):
        connection = Mock()
        connection.execute.return_value.fetchall.return_value = [{"report_key": "monthly:a"}]
        context = Mock()
        context.__enter__ = Mock(return_value=connection)
        context.__exit__ = Mock(return_value=False)
        with patch.object(reward_report_processing, "database_connection", return_value=context) as db:
            self.assertEqual(reward_report_processing.list_processed_reward_report_keys(9), {"monthly:a"})
        db.assert_called_once_with()
        connection.execute.assert_called_once()
        sql, args = connection.execute.call_args.args
        self.assertTrue(sql.strip().startswith("SELECT"))
        self.assertEqual(args, (9,))


if __name__ == "__main__":
    unittest.main()
