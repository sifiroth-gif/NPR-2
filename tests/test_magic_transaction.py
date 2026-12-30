"""End-to-end integration tests: synthetic databases only."""
from pathlib import Path
import tempfile
import unittest
from rpg_engine.engine import Campaign
from rpg_engine import magic_bridge, magic_rules


class MagicTransactionTests(unittest.TestCase):
    def test_atomic_confirmation_and_private_projection(self):
        with tempfile.TemporaryDirectory() as folder:
            game = Campaign.create(Path(folder) / "synthetic.sqlite", {
                "id": "synthetic-magic", "title": "Synthetic", "start_at": "1830-01-01T10:00:00",
                "location": "test", "player": {"id": "test-player", "name": "Test"},
                "rules": {"magic_profile": magic_bridge.PROFILE}})
            c = magic_rules.plan(turn_id="test.turn", check_id="test.magic", revision=0,
                effect="test", mode="cast", availability="established", knowledge="theory",
                missing=[], evidence="private evidence", chance=50, success="yes", failure="no")
            game.roll(**magic_rules.roll_request(c))
            packet = {"id": "test.turn", "expected_revision": 0, "at": "1830-01-01T10:00:01",
                "location": "test", "player_input": "synthetic", "text": "synthetic prose",
                "magic_checks": []}
            with self.assertRaises(ValueError):
                game.prepare(packet)
            packet["magic_checks"] = [c]
            draft = game.prepare(packet)
            accepted = game.confirm(packet["id"], draft["draft_sha"])
            self.assertEqual(accepted["revision"], 1)
            self.assertEqual(game.confirm(packet["id"], draft["draft_sha"]), accepted)
            self.assertNotIn("magic_checks", game.entry("turn", packet["id"]))
            self.assertEqual(game.entry("turn", packet["id"], audience="gm")["magic_checks"][0]["contract"], c)
            self.assertTrue(game.verify()["ok"])


if __name__ == "__main__":
    unittest.main()
