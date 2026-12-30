import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rpg_engine import git_state as gs, npr2_transport as t, npr2_direct as d, magic_rules
from rpg_engine.engine import Campaign, ConflictError

ROOT = Path(__file__).resolve().parents[1]

class DirectTests(unittest.TestCase):
    def test_chain_replay_and_conflict(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{
            "GIT_AUTHOR_NAME":"Test","GIT_AUTHOR_EMAIL":"test@example.invalid",
            "GIT_COMMITTER_NAME":"Test","GIT_COMMITTER_EMAIL":"test@example.invalid"}):
            root=Path(folder); remote=root/"remote.git"
            gs.git(root,"init","--bare",str(remote))
            game=Campaign.create(root/"seed.sqlite",{
                "id":"new","title":"Synthetic","start_at":"1830-01-01T10:00:00",
                "location":"test","player":{"id":"p","name":"Test"},"rules":t.PROFILES})
            state=gs.save(game,str(remote),t.STATE,"new")
            def head():
                return gs.git(root,"ls-remote",str(remote),"refs/heads/"+t.STATE).decode().split()[0]
            base=head()
            batch={"schema":d.SCHEMA,"instance":state["instance"],
                   "anchor":{"head":base,"revision":0},"turns":[]}
            def apply(b):
                return d.apply(b,ROOT,remote=str(remote),synthetic=True)
            self.assertEqual(apply(batch)["status"],"ready")
            for i in range(3):
                packet={"id":f"turn.{i+1}","expected_revision":i,
                    "at":f"1830-01-01T10:00:0{i+1}","location":"test",
                    "player_input":"Read.","text":f"Exact prose {i}.","magic_checks":[]}
                batch["turns"].append({"schema":t.SCHEMA,"nonce":f"direct00{i}",
                    "base":base,"instance":state["instance"],"op":"direct",
                    "payload":{"packet":packet,"predecessor":f"direct00{i-1}" if i else None}})
            self.assertEqual(apply({**batch,"turns":batch["turns"][:1]})["revision"],1)
            self.assertEqual(apply(batch)["revision"],3)
            accepted=head()
            self.assertEqual(apply(batch)["revision"],3)
            self.assertEqual(head(),accepted)
            final=root/"restored.sqlite"
            gs.load(str(remote),t.STATE,final)
            restored=Campaign(final)
            self.assertEqual(restored.verify()["revision"],3)
            for i in range(3):
                self.assertEqual(restored.entry("turn",f"turn.{i+1}")["text"],f"Exact prose {i}.")
            bad={**batch,"turns":batch["turns"][:2]}
            bad["turns"]=[bad["turns"][0],{**bad["turns"][1],"nonce":"conflict1"}]
            with self.assertRaises(ConflictError):
                apply(bad)
            self.assertEqual(head(),accepted)
            with self.assertRaises(ValueError):
                d.validate({**batch,"turns":batch["turns"]*2})
            contract=magic_rules.plan(turn_id="turn.1",check_id="check.1",revision=0,
                effect="test",mode="cast",availability="established",knowledge="practised",
                missing=[],evidence="test",chance=50,success="yes",failure="no")
            req=batch["turns"][0]
            with self.assertRaisesRegex(ValueError,"uncertain magic"):
                d.validate({**batch,"turns":[{**req,"payload":{**req["payload"],
                    "packet":{**req["payload"]["packet"],"magic_checks":[contract]}}}]})

if __name__=="__main__":
    unittest.main()
