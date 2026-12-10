"""Pinned clean-host restoration must keep using the recorded GCS generation."""

import base64
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from participant.table_pickup_pilot.vla_assets import download


class TestPinnedAssets(unittest.TestCase):
    def test_saved_generation_avoids_live_listing_and_verifies_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            model = folder / "base"
            inventory = folder / "snapshot.json"
            payload = b"checkpoint shard at the recorded generation"
            source = {
                "bucket": "openpi-assets",
                "name": "checkpoints/pi05_base/params/shard",
                "path": "params/shard",
                "generation": "4317",
                "size": len(payload),
                "md5Hash": base64.b64encode(hashlib.md5(payload).digest()).decode(),
            }
            inventory.write_text(json.dumps([source], indent=2) + "\n")
            with patch(
                "urllib.request.urlopen", return_value=io.BytesIO(payload)
            ) as request:
                download(model, inventory)
                request.assert_called_once_with(
                    "https://storage.googleapis.com/openpi-assets/checkpoints/pi05_base/params/shard?generation=4317",
                    timeout=240,
                )
            self.assertEqual((model / "params/shard").read_bytes(), payload)
            self.assertEqual(
                (model / "source-objects.json").read_bytes(), inventory.read_bytes()
            )
            with patch(
                "urllib.request.urlopen",
                side_effect=AssertionError("unexpected network"),
            ):
                download(model, inventory)
            (model / "params/shard").write_bytes(b"previous damaged local shard")
            with patch(
                "urllib.request.urlopen",
                return_value=io.BytesIO(b"incorrect upstream bytes"),
            ):
                with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                    download(model, inventory)
            self.assertEqual(
                (model / "params/shard").read_bytes(), b"previous damaged local shard"
            )
