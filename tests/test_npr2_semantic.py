"""Real E5 smoke test; only synthetic prose, never actual campaign data."""
import os
from pathlib import Path
import tempfile
import unittest
from rpg_engine import semantic_recall as s, meaning, sessions
from rpg_engine.engine import Campaign

class SemanticTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("NPR2_TEST_E5"), "optional actual E5 test")
    def test_real_model_exact_archived_passage(self):
        model=Path(os.environ["NPR2_TEST_E5"])
        info=meaning.fetch(model)
        self.assertEqual(info["revision"],meaning.REVISION)
        pin=s.model_id(model)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            game=Campaign.create(root/"game.sqlite",{"id":"test","title":"Synthetic",
                "start_at":"1830-01-01T10:00:00","location":"test","player":{"id":"p","name":"Test"}})
            prose="Старый друг передал врагам письмо, выдал имя товарища и нарушил данное обещание. "*30
            for i, body in enumerate([prose, "Кошка спала у тёплой печки и мурлыкала."]):
                packet={"id":f"turn.{i}","expected_revision":i,"at":"1830-01-01T10:00:00",
                    "location":"test","player_input":"Смотрю.","text":body}
                draft=game.prepare(packet);game.confirm(packet["id"],draft["draft_sha"])
            sessions.close(game,2,root/"archive"/"session-001.md")
            cache=root/"semantic.sqlite"
            s.build(game,cache,model,pin)
            with game.connection() as con:
                found=s.candidates(con,cache,model,pin,"Предательство верного товарища",
                    audience="player",limit=1,session=None,since=None,until=None,entities=(),include_superseded=False)
                from rpg_engine import history
                recall=history.recall(con,query="Предательство верного товарища",audience="player",semantic=found)
                top=next(r for r in recall["matches"] if "semantic" in r["channels"])
                self.assertEqual(top["id"],"turn.0")
                span=top["semantic_passage"]
                start,end=span["chars"]
                self.assertEqual(span["text"],prose[start:end])
            self.assertEqual(s.build(game,cache,model,pin)["status"],"current")

if __name__=="__main__":
    unittest.main()
