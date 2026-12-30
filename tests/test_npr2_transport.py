import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rpg_engine import git_state as gs, npr2_transport as t, magic_rules
from rpg_engine.engine import Campaign, ConflictError

ROOT = Path(__file__).resolve().parents[1]

class PublicTransportTests(unittest.TestCase):
    def test_roundtrip_compaction_and_replay(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
            "GIT_AUTHOR_NAME":"Test","GIT_AUTHOR_EMAIL":"test@example.invalid",
            "GIT_COMMITTER_NAME":"Test","GIT_COMMITTER_EMAIL":"test@example.invalid"}):
            root=Path(d); remote=root/"remote.git"
            gs.git(root,"init","--bare",str(remote))
            game=Campaign.create(root/"seed.sqlite",{
                "id":"new","title":"Synthetic","start_at":"1830-01-01T10:00:00",
                "location":"test","player":{"id":"p","name":"Test"},"rules":t.PROFILES})
            state=gs.save(game,str(remote),t.STATE,"new")
            instance=state["instance"]
            def head():
                return gs.git(root,"ls-remote",str(remote),"refs/heads/"+t.STATE).decode().split()[0]
            def req(nonce,op,payload):
                return {"schema":t.SCHEMA,"nonce":nonce,"base":head(),"instance":instance,"op":op,"payload":payload}
            def run(r):
                return t.execute(r,ROOT,remote=str(remote),synthetic=True)
            contract=magic_rules.plan(turn_id="turn.1",check_id="magic.1",revision=0,effect="test",
                mode="cast",availability="established",knowledge="theory",missing=[],
                evidence="test",chance=50,success="yes",failure="no")
            r=req("roll0001","roll",{"contract":contract}); roll=run(r)
            self.assertEqual(roll,run(r))
            with self.assertRaises(ConflictError):
                run({**r,"op":"context","payload":{}})
            prose="A silver letter. "*200
            packet={"id":"turn.1","expected_revision":0,"at":"1830-01-01T10:00:01",
                "location":"test","player_input":"Read.","text":prose,"magic_checks":[contract]}
            draft=run(req("draft001","prepare",{"packet":packet}))
            self.assertNotIn("text",draft["result"])
            with self.assertRaises(ConflictError):
                run({**r,"nonce":"stale001"})
            confirmed=run(req("confirm01","confirm",{"turn_id":"turn.1","draft_sha":draft["result"]["draft_sha"]}))
            self.assertEqual(confirmed["result"]["text"],prose)
            closed=run(req("closure01","close",{"expected_revision":1,"author_review":{"previous":None,"changes":[]}}))
            self.assertEqual(closed["revision"],2)
            recalled=run(req("receipt01","receipt",{"turn_id":"turn.1"}))
            self.assertEqual(recalled["result"]["text"],prose)
            again=run(req("confirm02","confirm",{"turn_id":"turn.1","draft_sha":draft["result"]["draft_sha"]}))
            self.assertEqual(again["result"]["text"],prose)
            context=run(req("context01","context",{"query":"silver letter"}))
            self.assertEqual(context["result"]["live"]["revision"],2)
            self.assertEqual(run(r),roll)
            final=root/"restored.sqlite"
            gs.load(str(remote),t.STATE,final)
            self.assertEqual(Campaign(final).entry("turn","turn.1")["text"],prose)
            self.assertEqual(Campaign(final).verify()["revision"],2)

    def test_play_atomic_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
            "GIT_AUTHOR_NAME":"Test","GIT_AUTHOR_EMAIL":"test@example.invalid",
            "GIT_COMMITTER_NAME":"Test","GIT_COMMITTER_EMAIL":"test@example.invalid"}):
            root=Path(d); remote=root/"remote.git"
            gs.git(root,"init","--bare",str(remote))
            game=Campaign.create(root/"seed.sqlite",{
                "id":"new","title":"Synthetic","start_at":"1830-01-01T10:00:00",
                "location":"test","player":{"id":"p","name":"Test"},"rules":t.PROFILES})
            state=gs.save(game,str(remote),t.STATE,"new")
            def head():
                return gs.git(root,"ls-remote",str(remote),"refs/heads/"+t.STATE).decode().split()[0]
            base=head()
            packet={"id":"turn.1","expected_revision":0,"at":"1830-01-01T10:00:01",
                "location":"test","player_input":"Read.","text":"Exact prose.","magic_checks":[]}
            request={"schema":t.SCHEMA,"nonce":"play0001","base":base,"instance":state["instance"],
                "op":"play","payload":{"packet":packet}}
            def run(r):
                return t.execute(r,ROOT,remote=str(remote),synthetic=True)
            bad=dict(packet); del bad["magic_checks"]
            with self.assertRaises(ValueError):
                run({**request,"nonce":"invalid01","payload":{"packet":bad}})
            self.assertEqual(head(),base)
            result=run(request)
            accepted=head()
            self.assertNotEqual(base,accepted)
            self.assertEqual(result["revision"],1)
            self.assertEqual(result["result"]["status"],"confirmed")
            self.assertEqual(result["result"]["text"],packet["text"])
            self.assertEqual(run(request),result)
            self.assertEqual(head(),accepted)
            with self.assertRaises(ConflictError):
                run({**request,"payload":{"packet":{**packet,"text":"Changed."}}})
            with self.assertRaises(ConflictError):
                run({**request,"nonce":"stale001"})
            final=root/"restored.sqlite"
            gs.load(str(remote),t.STATE,final)
            restored=Campaign(final)
            self.assertEqual(restored.entry("turn","turn.1")["text"],packet["text"])
            self.assertEqual(restored.verify()["revision"],1)
            self.assertFalse(restored.verify()["pending"])

    def test_production_gate(self):
        request={"schema":t.SCHEMA,"nonce":"test0001","base":"a"*40,"instance":"b"*64,"op":"context","payload":{}}
        import json
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{"GITHUB_REPOSITORY":"sifiroth-gif/NPR-2"}):
            (Path(folder)/"CAMPAIGN.json").write_text(json.dumps({"repository":"sifiroth-gif/NPR-2","status":"unconfigured","started":False}))
            with self.assertRaisesRegex(ValueError,"not explicitly initialized"):
                t.execute(request,Path(folder))

if __name__=="__main__":
    unittest.main()
