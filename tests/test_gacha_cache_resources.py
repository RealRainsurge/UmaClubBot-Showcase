"""Cache refresh preserves the old data if download or serialization fails."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from gacha import gacha_import


class GachaCacheResourcesTests(unittest.TestCase):
    def test_session_and_temp_cleanup_after_partial_serialization(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            old = [{"id": 1}]
            new = [{"id": 2}]
            urls = {name: f"https://example.test/{name}" for name in gacha_import.DATASETS}
            for settings in gacha_import.DATASETS.values():
                (directory / settings["local_filename"]).write_text(json.dumps(old), encoding="utf-8")
            session = mock.MagicMock()
            response = session.__enter__.return_value.get.return_value
            response.json.return_value = new

            def fail_after_partial_write(data, stream, **kwargs):
                stream.write("[")
                raise OSError("synthetic disk write failure")

            with (
                mock.patch.object(gacha_import, "GACHA_DATA_DIR", tmp),
                mock.patch.object(gacha_import, "discover_dataset_urls", return_value=urls),
                mock.patch.object(gacha_import.requests, "Session", return_value=session),
                mock.patch.object(gacha_import.json, "dump", side_effect=fail_after_partial_write),
            ):
                with self.assertRaises(OSError):
                    gacha_import.update_gacha_data()
            session.__exit__.assert_called_once()
            for settings in gacha_import.DATASETS.values():
                self.assertEqual(json.loads((directory / settings["local_filename"]).read_text()), old)
            self.assertEqual(list(directory.glob("*.tmp")), [])

            session.reset_mock()
            with (
                mock.patch.object(gacha_import, "GACHA_DATA_DIR", tmp),
                mock.patch.object(gacha_import, "discover_dataset_urls", return_value=urls),
                mock.patch.object(gacha_import.requests, "Session", return_value=session),
            ):
                gacha_import.update_gacha_data()
            session.__exit__.assert_called_once()
            for settings in gacha_import.DATASETS.values():
                self.assertEqual(json.loads((directory / settings["local_filename"]).read_text()), new)
            self.assertEqual(json.loads((directory / "sources.json").read_text()), urls)
            self.assertEqual(list(directory.glob("*.tmp")), [])
