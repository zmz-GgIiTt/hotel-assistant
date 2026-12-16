"""Keep the recruitment demo in sync with synthetic guest responses."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant.examples.export_showcase import export


class ShowcaseTest(unittest.TestCase):
    @patch("httpx.post", side_effect=AssertionError("No external model calls in showcase"))
    @patch("assistant.knowledge.urlopen", side_effect=AssertionError("No external answer service"))
    def test_static_sample_matches_guest_flow(self, urlopen, post):
        folder = Path(__file__).resolve().parents[1] / "showcase"
        sample = (folder / "samples.js").read_text(encoding="utf-8").strip()
        data = json.loads(sample.removeprefix("const sample = ").removesuffix(";"))
        self.assertEqual(data, json.loads(json.dumps(export())))
        first = data["examples"][0]["tasks"]
        self.assertEqual(first[2], {"kind": "route", "after": 1, "mode": "walking"})
        self.assertEqual(first[3], {"kind": "room", "items": {"water": 2}})
        for example in data["examples"]:
            for task in example["tasks"]:
                self.assertLessEqual(set(task), {"kind", "text", "sources", "names", "after", "mode", "items"})
        for forbidden in ("reply_id", "expires_at", "stay_id", "session_hash", "Authorization", "HOTEL_"):
            self.assertNotIn(forbidden, sample)
        self.assertLess(sum(f.stat().st_size for f in folder.iterdir() if f.is_file()), 20_000_000)
        urlopen.assert_not_called()
        post.assert_not_called()
