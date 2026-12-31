import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["DEADLINE_RADAR_DATA"] = str(Path(tempfile.mkdtemp()) / "reminders.json")

import agent  # noqa: E402


class BriefingTest(unittest.TestCase):
    def setUp(self):
        agent.save_reminders([
            {"title": "Soon thing", "due": "2027-01-02T15:00:00+07:00", "note": "do it"},
            {"title": "Later thing", "due": "2027-01-20T15:00:00+07:00", "note": ""},
            {"title": "Missed thing", "due": "2026-12-30T15:00:00+07:00", "note": ""},
        ])

    def test_urgency_and_order(self):
        now = datetime(2027, 1, 1, 0, 30, tzinfo=agent.WIB)
        b = agent.build_briefing(now=now, include_github=False)
        titles = [r["title"] for r in b["reminders"]]
        self.assertEqual(titles, ["Missed thing", "Soon thing", "Later thing"])
        urg = {r["title"]: r["urgency"] for r in b["reminders"]}
        self.assertEqual(urg["Missed thing"], "overdue")
        self.assertEqual(urg["Soon thing"], "urgent")
        self.assertEqual(urg["Later thing"], "upcoming")
        self.assertIn("URGENT", b["text"])

    def test_add_reminder_persists(self):
        agent.add_reminder("New", "2027-02-01T09:00:00+07:00")
        saved = json.loads(Path(os.environ["DEADLINE_RADAR_DATA"]).read_text())
        self.assertTrue(any(r["title"] == "New" for r in saved))

    def test_humanize(self):
        self.assertEqual(agent.humanize(timedelta(days=1, hours=2)), "1d 2h left")
        self.assertEqual(agent.humanize(timedelta(hours=-3)), "3h 0m ago")


if __name__ == "__main__":
    unittest.main()
