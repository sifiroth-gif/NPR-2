import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from rpg_engine import private_runtime as p

INSTANCE = 'a' * 64


class FakeGame:
    def __init__(self, path):
        self.path = path

    def verify(self):
        return {'ok': True, 'instance': INSTANCE, 'campaign_id': 'new', 'revision': 7, 'generation': 12}

    def context(self, **kw):
        return {'campaign': {'rules': dict(p.PROFILES)}}

    def prepare(self, packet):
        return {'status': 'prepared', 'draft_sha': 'b'*64, 'text': 'not committed'}

    def confirm(self, turn_id, draft_sha):
        return {'status': 'confirmed', 'text': 'exact text'}

    def entry(self, kind, ident, *, audience):
        return {'kind': kind, 'id': ident, 'audience': audience}

    def checkpoint(self, path):
        path.write_bytes(b'synthetic checkpoint')
        return {**self.verify(), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


class PrivateRuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.db = self.root / 'campaign.sqlite'
        self.db.touch(mode=0o600)

    def host(self, **kwargs):
        return p.Host(self.root, self.root, INSTANCE, game_factory=FakeGame, **kwargs)

    def req(self, op, **payload):
        return dict(schema=p.SCHEMA, instance=INSTANCE, op=op, payload=payload)

    def test_owner_only_permissions(self):
        os.chmod(self.db, 0o644)
        with self.assertRaises(ValueError):
            self.host()

    def test_refuse_git(self):
        (self.root / '.git').mkdir()
        with self.assertRaises(ValueError):
            self.host()

    def test_refuse_symlink(self):
        self.db.unlink()
        self.db.symlink_to(self.root / 'missing')
        with self.assertRaises(ValueError):
            self.host()

    def test_instance_and_scope(self):
        host = self.host()
        with self.assertRaises(ValueError):
            host.dispatch({**self.req('receipt', turn_id='turn'), 'instance': 'c'*64})
        with self.assertRaises(ValueError):
            self.host(campaign_id='wrong')

    def test_draft_withheld_confirm_exact(self):
        host = self.host()
        self.assertNotIn('text', host.dispatch(self.req('prepare', packet={})))
        self.assertEqual(host.dispatch(self.req('confirm', turn_id='t', draft_sha='b'*64))['text'], 'exact text')

    def test_receipt_player_projection(self):
        self.assertEqual(self.host().dispatch(self.req('receipt', turn_id='t'))['audience'], 'player')

    def test_no_arbitrary_paths(self):
        host = self.host()
        for request in [self.req('checkpoint', path='/tmp/x'), self.req('init'), self.req('receipt', turn_id='../x')]:
            with self.assertRaises(ValueError):
                host.dispatch(request)

    def test_checkpoint_exact_repeat_and_corruption(self):
        host = self.host()
        first = host.dispatch(self.req('checkpoint'))
        self.assertEqual(first, host.dispatch(self.req('checkpoint')))
        target = self.root / 'checkpoints' / first['checkpoint']
        self.assertEqual(target.stat().st_mode & 0o077, 0)
        target.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            host.dispatch(self.req('checkpoint'))

    def test_restore_pinned_receipt_and_no_overwrite(self):
        first = self.host().checkpoint()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)
            with self.assertRaises(ValueError):
                p.restore_checkpoint(self.root, target, first['sha256'], INSTANCE, 6, 12, game_factory=FakeGame)
            self.assertEqual(list(target.iterdir()), [])
            self.assertEqual(p.restore_checkpoint(self.root, target, first['sha256'], INSTANCE, 7, 12,
                                                  game_factory=FakeGame)['revision'], 7)
            self.assertEqual((target / 'campaign.sqlite').read_bytes(), b'synthetic checkpoint')
            with self.assertRaises(ValueError):
                p.restore_checkpoint(self.root, target, first['sha256'], INSTANCE, 7, 12, game_factory=FakeGame)


if __name__ == '__main__':
    unittest.main()
