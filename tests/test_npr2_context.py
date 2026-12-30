"""Synthetic only; does not initialize the actual NPR-2 campaign."""
import tempfile
import unittest
from pathlib import Path
from rpg_engine import new_author, npr2_context, author_attention
from rpg_engine.engine import Campaign

ROOT = Path(__file__).resolve().parents[1]


class NPR2ContextTests(unittest.TestCase):
    def test_inherited_education_without_game_cursor(self):
        result = new_author.project(ROOT)
        self.assertEqual(result["namespace"], new_author.NAMESPACE)
        self.assertEqual(len(result["direction"]), 3)
        self.assertIn("affect", result)
        self.assertNotIn("cursor", result)

    def test_scope_and_no_write(self):
        with tempfile.TemporaryDirectory() as folder:
            game = Campaign.create(Path(folder) / "test.sqlite", {
                "id": "test-context", "title": "Synthetic", "start_at": "1830-01-01T10:00:00",
                "location": "test", "player": {"id": "p", "name": "Test"},
                "rules": {"context_profile": npr2_context.PROFILE}})
            before = game.verify()
            result = game.npr2_context(ROOT, query="synthetic", until="1830-01-01T11:00:00")
            self.assertEqual(result["live"]["revision"], 0)
            self.assertEqual(result["visibility"], "gm_only")
            self.assertEqual(before, game.verify())
            self.assertNotIn("author_education", game.context(audience="player"))
            self.assertIsNone(result["echo"])

    def test_wrong_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            game = Campaign.create(Path(folder) / "test.sqlite", {
                "id": "test-context", "title": "Synthetic", "start_at": "1830-01-01T10:00:00",
                "location": "test", "player": {"id": "p", "name": "Test"}})
            with self.assertRaises(ValueError):
                game.npr2_context(ROOT)

    def test_later_author_meaning_takes_precedence(self):
        inherited = {"direction": [{"id": "aim"}], "focus": [{"id": "note"}],
                     "peripheral": [], "affect": {"background": [{"id": "note"}]}}
        new = {"superseded": [{"kind": "direction", "id": "aim"},
                              {"kind": "experience", "id": "note"}]}
        view = npr2_context._overlay_education(inherited, new)
        self.assertEqual(view["direction"], [])
        self.assertEqual(view["focus"], [])
        self.assertEqual(view["affect"]["background"], [])
        self.assertEqual(inherited["direction"], [{"id": "aim"}])

    def test_echo_not_recent_or_reconstructed(self):
        row = dict(kind="turn", session=1, id="a", source_status="recorded")
        self.assertIsNone(npr2_context._echo([row], {"a"}, 2))
        self.assertIsNone(npr2_context._echo([row], set(), 1))
        self.assertEqual(npr2_context._echo([row], set(), 2)["source"]["id"], "a")
        self.assertIsNone(npr2_context._echo([{**row, "source_status": "reconstructed"}], set(), 2))


if __name__ == "__main__":
    unittest.main()
