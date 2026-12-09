import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from core import Blocked, Candidate, Runtime, dump, plan_load
from finder import reviewed, search
from media import acquire, windows, write_subtitles
from providers import commons, license_fields


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.rt = Runtime(self.root, self.root / "log.jsonl", 4, 10)

    def tearDown(self):
        self.temp.cleanup()

    def test_missing_key_and_paid_budget_never_send_requests(self):
        seg = {"id": "s", "kind": "speaker", "brief": "Original voice", "queries": ["example"]}
        with patch.dict("os.environ", {"VMF_FILMOT_KEY": "demo"}), patch("requests.request") as request:
            rows, status = search(seg, self.rt, "economy", ["filmot"], self.root / "plan.json")
        self.assertEqual([], rows)
        self.assertEqual("BLOCKED", status["filmot"]["state"])
        request.assert_not_called()

    def test_caps_account_for_paid_reservations(self):
        rt = Runtime(self.root, self.root / "log", 5, 10, {"p": {"max_usd": 0.2, "max_calls": 10, "usd_per_call_ceiling": 0.1}})
        rt.reserve("p", True)
        rt.reserve("p", True)
        with self.assertRaises(Blocked):
            rt.reserve("p", True)

    def test_restricted_source_never_downloads(self):
        c = Candidate("commons", "1", "Clip", "https://commons.wikimedia.org/wiki/File:Example", "archive",
                      media_url="https://upload.wikimedia.org/1.mp4", rights="unknown")
        with patch("requests.get") as request, self.assertRaises(Blocked):
            acquire(self.rt, c)
        request.assert_not_called()

    def test_licensing_and_ogg_video(self):
        self.assertEqual("unknown", license_fields("https://creativecommons.org/licenses/by-nd/4.0/", "")[0])
        self.assertEqual("licensed", license_fields("https://creativecommons.org/licenses/by-sa/4.0/", "")[0])
        with patch.object(self.rt, "json", return_value={"query": {"pages": {"1": {
            "pageid": 1, "title": "File:Clip.ogv", "imageinfo": [{
                "mime": "application/ogg", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Clip.ogv",
                "extmetadata": {"License": {"value": "pd"}, "Copyrighted": {"value": "False"}},
            }],
        }}}}):
            candidate, = commons(self.rt, "Clip", 3, {})
        self.assertEqual("public_domain", candidate.rights)
        self.assertEqual("Clip.ogv", candidate.title)

    def test_unknown_hard_constraint_and_speech_paraphrase_are_rejected(self):
        item = {"window": [8, 13]}
        seg = {"kind": "quote", "quote": "Think for yourself", "hard": ["original dialogue"]}
        decision = {"method": "codex:frames", "reason": "clear", "visual_reviewed": True,
                    "hard": ["pass"], "source_verified": True, "source_evidence": "original transcript and frames",
                    "speech_verified": True, "spoken_text": "Think for yourself.",
                    "scores": {"semantic": 90, "speech": 93, "source": 90}}
        self.assertIsNotNone(reviewed(seg, {}, item, decision))
        self.assertIsNone(reviewed(seg, {}, item, {**decision, "hard": ["unknown"]}))
        self.assertIsNone(reviewed(seg, {}, item, {**decision, "spoken_text": "Use your own judgment."}))
        self.assertIsNone(reviewed(seg, {}, item, {**decision, "window": [4, 9]}))

    def test_hard_constraints_are_not_mutated(self):
        plan = self.root / "plan.json"
        dump(plan, {"mode": "D", "segments": [
            {"id": "segment_1", "kind": "visual", "brief": "Rain", "queries": ["rain"], "hard": ["vertical"]},
        ]})
        self.assertEqual(["vertical"], plan_load(plan)["segments"][0]["hard"])

    def test_samples_and_subtitles_use_source_relative_seconds(self):
        c = Candidate("local", "test", "Clip", "", "local", start_hint=10, end_hint=15)
        self.assertEqual([(10, 15)], list(windows(c, {"duration": 40}, 5, 4)))
        f = self.root / "out.vtt"
        self.assertTrue(write_subtitles(f, [{"start": 9, "end": 12, "text": "<b>Hi"}], [10, 15]))
        self.assertIn("00:00:00.000 --> 00:00:02.000\n&lt;b&gt;Hi", f.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
