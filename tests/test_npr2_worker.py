import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from rpg_engine import npr2_worker as w, git_state as gs

class ProbeTests(unittest.TestCase):
    def test_synthetic_command_delivery(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{
            "GIT_AUTHOR_NAME":"Test","GIT_AUTHOR_EMAIL":"test@example.invalid",
            "GIT_COMMITTER_NAME":"Test","GIT_COMMITTER_EMAIL":"test@example.invalid"}):
            root=Path(d);remote=root/"remote.git"; checkout=root/"work"
            gs.git(root,"init","--bare",str(remote))
            checkout.mkdir();gs.git(checkout,"init")
            (checkout/w.PROBE).write_text('{"schema":"npr2-probe/1","nonce":"probe0001"}')
            gs.git(checkout,"add",w.PROBE)
            gs.git(checkout,"commit","-m","probe")
            gs.git(checkout,"push",str(remote),"HEAD:"+w.CHAT)
            head=gs.fetch_state(checkout,str(remote),w.CHAT)
            result=w.publish_probe(checkout,str(remote),head)
            self.assertEqual(result["status"],"ok")
            latest=gs.fetch_state(checkout,str(remote),w.CHAT)
            self.assertEqual(result,w.publish_probe(checkout,str(remote),latest))
            self.assertNotEqual(head,latest)
            self.assertEqual(latest,gs.fetch_state(checkout,str(remote),w.CHAT))

if __name__=="__main__":
    unittest.main()
