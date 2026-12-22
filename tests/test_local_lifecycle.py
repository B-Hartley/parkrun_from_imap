"""Exercise local setup/reload/migration and guard against remote-access regressions."""

import ast
from unittest import TestCase

from parkrun_email_tests.local_data import prepare_saved_data
from test_email_import import ROOT


class MigrationTests(TestCase):
    def test_existing_records_survive_and_names_are_materialised(self):
        cached = {
            "runs": [
                {"eventId": 1, "date": "2026-01-01", "time": "00:23:00"},
                {"eventId": 2, "date": "2026-01-02", "time": "00:24:00"},
            ],
            "total_runs": 2,
            "personal_best": "22:00",
            "pb_event_id": 1,
            "pb_location": "Old Park",
            "records_version": 1,
            "history_complete": True,
        }
        data = prepare_saved_data(cached, "Runner")
        self.assertEqual(data["runs"][0]["eventName"], "Old Park")
        self.assertEqual(data["runs"][1]["eventName"], "Event 2")
        self.assertEqual(data["personal_best"], "22:00")
        self.assertEqual(data["unique_locations"], 2)
        self.assertNotIn("eventName", cached["runs"][0])
        self.assertEqual(data, prepare_saved_data(data, "Runner"))

    def test_empty_setup_does_not_invent_totals(self):
        data = prepare_saved_data(None, "Runner")
        self.assertIsNone(data["total_runs"])
        self.assertIsNone(data["volunteer_count"])
        self.assertFalse(data["history_complete"])

    def test_no_network_clients_or_removed_platforms(self):
        root = ROOT / "custom_components/parkrun5k"
        banned = {
            "aiohttp",
            "requests",
            "httpx",
            "urllib",
            "socket",
            "selenium",
            "playwright",
            "subprocess",
        }
        for path in root.glob("*.py"):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                imports = (
                    [a.name for a in node.names]
                    if isinstance(node, ast.Import)
                    else [node.module or ""]
                    if isinstance(node, ast.ImportFrom)
                    else []
                )
                self.assertFalse({m.split(".")[0] for m in imports} & banned, path.name)
        for removed in (
            "events.py",
            "button.py",
            "select.py",
            "binary_sensor.py",
            "html_import.py",
        ):
            self.assertFalse((root / removed).exists())
