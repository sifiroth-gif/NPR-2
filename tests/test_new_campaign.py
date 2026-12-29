import tempfile
import unittest
from pathlib import Path
from rpg_engine import new_campaign

class NewCampaignTests(unittest.TestCase):
    def test_unstarted_readiness(self):
        r = new_campaign.check()
        self.assertTrue(r["ok"])
        self.assertFalse(r["started"])
        self.assertIsNone(r["runtime"])
        self.assertEqual(r["author_notes"], 12)
        self.assertEqual(r["author_interests"], 3)
        self.assertEqual(r["affect_entries"], 2)

    def test_no_game_commands(self):
        for command in ("init", "hot-bootstrap", "hot-fold", "prepare", "confirm",
                        "git-save", "git-load", "live-preflight", "session-close"):
            with self.subTest(command=command), self.assertRaises(ValueError):
                new_campaign.guard_cli(command)
        for command in ("template", "new-setting", "model-id"):
            new_campaign.guard_cli(command)

    def test_missing_manifest_fails_closed_for_new_checkout(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "campaigns/new"
            p.mkdir(parents=True)
            (p / "GM_CORE.md").write_text("test", encoding="utf-8")
            with self.assertRaises(ValueError):
                new_campaign.guard_cli("init", folder)

if __name__ == "__main__":
    unittest.main()
