"""Supported HD artifacts and binary recording containers stay outside source control."""

import json
from pathlib import Path
import runpy
import unittest


check_path = Path(__file__).resolve().parents[1] / "script/check_repository_privacy.py"
reject_reason = runpy.run_path(str(check_path))["reason"]


class InputPrivacyTests(unittest.TestCase):
    def test_recording_inputs(self):
        for name in ("other.NPZ", "result.npy"):
            self.assertIsNotNone(reject_reason(name, b""))
        for payload in ({"42": [None] * 180}, dict(unit_id=[], firing_rate_hz=[], occupancy_time_s=[]),
                        dict(units=[], schema_version=1, occupancy_time_s=[])):
            self.assertIsNotNone(reject_reason("renamed.json", json.dumps(payload).encode()))
        self.assertIsNone(reject_reason("settings.json", b'{"version": 3}'))
