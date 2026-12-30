"""Only synthetic sessions; exact archive and author revision receipts."""
from pathlib import Path
import tempfile
import unittest
from rpg_engine import author_ledger, sessions, npr2_context
from rpg_engine.engine import Campaign


class AuthorLedgerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.game = Campaign.create(self.root / "test.sqlite", {
            "id": "test-author", "title": "Synthetic", "start_at": "1830-01-01T10:00:00",
            "location": "test", "player": {"id": "p", "name": "Test"},
            "rules": {"context_profile": npr2_context.PROFILE}})
        packet = {"id": "test.turn", "expected_revision": 0, "at": "1830-01-01T10:00:01",
                  "location": "test", "player_input": "synthetic player", "text": "synthetic prose"}
        draft = self.game.prepare(packet)
        self.game.confirm(packet["id"], draft["draft_sha"])
        with self.game.connection() as con:
            self.ref = author_ledger.source(con, "test.turn")
        self.review = {"previous": None, "changes": [
            {"kind": "experience", "id": "test.experience", "status": "current",
             "text": "private reflection", "basis": "synthetic scene", "sources": [self.ref]}]}
        self.destination = self.root / "archive" / "session-001.md"

    def test_exact_close_and_private_author_chain(self):
        receipt = sessions.close(self.game, 1, self.destination, author_review=self.review)
        self.assertEqual(receipt["revision"], 2)
        self.assertIn("synthetic prose", self.destination.read_text())
        self.assertNotIn("private reflection", self.destination.read_text())
        with self.game.connection() as con:
            self.assertEqual(author_ledger.source(con, "test.turn"), self.ref)
            data = author_ledger.project(con)
            self.assertEqual(data["latest"], receipt["author_review"])
            self.assertEqual(data["current"][0]["id"], "test.experience")
        self.assertNotIn("author_development", self.game.context(audience="player"))
        self.assertEqual(sessions.close(self.game, 1, self.destination,
                         author_review=self.review)["author_review"], receipt["author_review"])
        with self.assertRaises(ValueError):
            sessions.close(self.game, 1, self.destination, author_review={"previous": None, "changes": []})

    def test_no_bypass_or_bad_source(self):
        with self.assertRaises(ValueError):
            self.game.next_session(1)
        with self.assertRaises(ValueError):
            sessions.close(self.game, 1, self.destination)
        bad = {"previous": None, "changes": [{**self.review["changes"][0],
               "sources": [{"turn": "test.turn", "sha256": "0"*64}]}]}
        with self.assertRaises(ValueError):
            sessions.close(self.game, 1, self.destination, author_review=bad)
        self.assertEqual(self.game.verify()["revision"], 1)
        self.assertFalse(self.destination.exists())

    def test_no_change_is_explicit_and_valid(self):
        result = sessions.close(self.game, 1, self.destination, author_review={"previous": None, "changes": []})
        self.assertEqual(result["next_session"], 2)
        with self.game.connection() as con:
            self.assertEqual(author_ledger.project(con)["current"], [])


if __name__ == "__main__":
    unittest.main()
