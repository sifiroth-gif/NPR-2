import tempfile
from pathlib import Path
import unittest
from rpg_engine.engine import Campaign
from rpg_engine import npr2_echo, npr2_context

class EchoTests(unittest.TestCase):
    def test_return_and_cooldown(self):
        with tempfile.TemporaryDirectory() as d:
            game=Campaign.create(Path(d)/"game.sqlite",{"id":"test","title":"Synthetic",
                "start_at":"1830-01-01T10:00:00","location":"test",
                "player":{"id":"p","name":"Test"},"rules":{"context_profile":npr2_context.PROFILE}})
            def play(i,text,echo=None):
                packet={"id":f"turn.{i}","expected_revision":i,"at":"1830-01-01T10:00:00",
                    "location":"test","player_input":"Observe.","text":text}
                if echo: packet["echo_return"]=echo
                draft=game.prepare(packet)
                return game.confirm(packet["id"],draft["draft_sha"])
            play(0,"Серебряный медальон. Бирюзовая печать лежала в шкатулке.")
            for i in range(1,5):
                play(i,"Ordinary unrelated conversation.")
            with game.connection() as con:
                echo=npr2_echo.propose(con,"серебряный медальон бирюзовая печать",at="1830-01-01T10:00:00")
                self.assertEqual(echo["source"]["id"],"turn.0")
                self.assertIsNone(npr2_echo.propose(con,"ordinary unrelated",at="1830-01-01T10:00:00"))
            play(5,"Медальон принесли обратно.",{"source":"turn.0","event":"Предмет вернулся через владельца."})
            with game.connection() as con:
                self.assertIsNone(npr2_echo.propose(con,"серебряный медальон бирюзовая печать",at="1830-01-01T10:00:00"))
            with self.assertRaises(ValueError):
                play(6,"Again.",{"source":"turn.0","event":"again"})
            self.assertNotIn("echo_return",game.entry("turn","turn.5"))

if __name__=="__main__":
    unittest.main()
