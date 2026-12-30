import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rpg_engine import git_state as gs, npr2_bootstrap as b, npr2_transport as t, world
from rpg_engine.engine import Campaign, ConflictError

class BootstrapTests(unittest.TestCase):
    def test_explicit_setup_once_and_first_context(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{
            "GIT_AUTHOR_NAME":"Test","GIT_AUTHOR_EMAIL":"test@example.invalid",
            "GIT_COMMITTER_NAME":"Test","GIT_COMMITTER_EMAIL":"test@example.invalid"}):
            root=Path(d);remote=root/"remote.git"; checkout=root/"marker";code=root/"code"
            gs.git(root,"init","--bare",str(remote))
            checkout.mkdir();gs.git(checkout,"init")
            (checkout/"NPR_STATUS.json").write_text(json.dumps(b.MARKER))
            (checkout/"README.md").write_text("reserved")
            gs.git(checkout,"add",".");gs.git(checkout,"commit","-m","marker")
            gs.git(checkout,"push",str(remote),"HEAD:refs/heads/"+t.STATE)
            def head():
                return gs.git(root,"ls-remote",str(remote),"refs/heads/"+t.STATE).decode().split()[0]
            setup={"id":"new","title":"Synthetic","start_at":"1830-01-01T10:00:00","location":"test",
                   "player":{"id":"p","name":"Test"},"rules":t.PROFILES}
            req={"schema":b.SCHEMA,"nonce":"boot0001","base":head(),"setup":setup}
            manifest={"repository":"sifiroth-gif/NPR-2","campaign_id":"new",
                "status":"initializing","started":False,"world":"synthetic","player":setup["player"],
                "runtime":t.SCHEMA,"game_state_branch":t.STATE,"start_nonce":req["nonce"],
                "setup_sha256":world.sha_json(setup)}
            code.mkdir()
            p=code/"CAMPAIGN.json"
            p.write_text(json.dumps({**manifest,"status":"unconfigured"}))
            with self.assertRaises(ValueError):b.execute(req,code,remote=str(remote),synthetic=True)
            self.assertEqual(head(),req["base"])
            p.write_text(json.dumps(manifest))
            with self.assertRaises(ValueError):
                b.execute({**req,"setup":{**setup,"title":"Changed"}},code,remote=str(remote),synthetic=True)
            result=b.execute(req,code,remote=str(remote),synthetic=True)
            self.assertEqual(result["revision"],0)
            self.assertEqual(result["turns"],0)
            self.assertEqual(result,b.execute(req,code,remote=str(remote),synthetic=True))
            first_head=head()
            p.write_text(json.dumps({**manifest,"status":"active","started":True}))
            self.assertEqual(result,b.execute(req,code,remote=str(remote),synthetic=True))
            self.assertEqual(first_head,head())
            final=root/"restored.sqlite";gs.load(str(remote),t.STATE,final)
            self.assertEqual(Campaign(final).verify()["instance"],result["instance"])
            self.assertEqual(Campaign(final).context()["recent"],[])
            wrong={**req,"nonce":"boot0002","base":head()}
            p.write_text(json.dumps({**manifest,"start_nonce":wrong["nonce"]}))
            with self.assertRaises(ConflictError):
                b.execute(wrong,code,remote=str(remote),synthetic=True)

if __name__=="__main__":
    unittest.main()
