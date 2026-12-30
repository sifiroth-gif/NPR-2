"""Synthetic private host recovery on the actual SQLite engine; never real state."""
import os
from pathlib import Path
import tempfile
import unittest
from rpg_engine.engine import Campaign
from rpg_engine import private_runtime as p, magic_rules

ROOT = Path(__file__).resolve().parents[1]


class PrivateRecoveryTests(unittest.TestCase):
    def test_real_checkpoint_restart_and_exact_archive(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            folder, restored = Path(source), Path(target)
            game = Campaign.create(folder / 'campaign.sqlite', {
                'id': 'new', 'title': 'Synthetic', 'start_at': '1830-01-01T10:00:00',
                'location': 'test', 'player': {'id': 'p', 'name': 'Test'}, 'rules': p.PROFILES})
            os.chmod(game.path, 0o600)
            instance = game.verify()['instance']
            host = p.Host(folder, ROOT, instance)
            def request(op, **payload):
                return dict(schema=p.SCHEMA, instance=instance, op=op, payload=payload)
            c = magic_rules.plan(turn_id='test.turn', check_id='test.magic', revision=0,
                effect='synthetic', mode='cast', availability='established', knowledge='theory',
                missing=[], evidence='test', chance=50, success='yes', failure='no')
            roll = host.dispatch(request('roll', contract=c))
            packet = {'id': 'test.turn', 'expected_revision': 0, 'at': '1830-01-01T10:00:01',
                      'location': 'test', 'player_input': 'synthetic input', 'text': 'synthetic exact scene',
                      'magic_checks': [c]}
            draft = host.dispatch(request('prepare', packet=packet))
            self.assertNotIn('text', draft)
            snap = host.dispatch(request('checkpoint'))
            p.restore_checkpoint(folder, restored, snap['sha256'], instance, snap['revision'], snap['generation'])
            host2 = p.Host(restored, ROOT, instance)
            self.assertEqual(host2.dispatch(request('roll', contract=c)), roll)
            confirmed = host2.dispatch(request('confirm', turn_id='test.turn', draft_sha=draft['draft_sha']))
            self.assertEqual(confirmed['text'], packet['text'])
            self.assertEqual(host2.dispatch(request('confirm', turn_id='test.turn', draft_sha=draft['draft_sha'])), confirmed)
            ctx = host2.dispatch(request('context', query='synthetic'))
            self.assertEqual(ctx['live']['revision'], 1)
            self.assertEqual(ctx['visibility'], 'gm_only')
            close = host2.dispatch(request('close', expected_revision=1, author_review={'previous': None, 'changes': []}))
            self.assertEqual(close['next_session'], 2)
            self.assertIn(packet['text'], (restored / 'archive' / 'session-001.md').read_text())
            self.assertEqual(host2.dispatch(request('receipt', turn_id='test.turn'))['text'], packet['text'])
            self.assertEqual(host2.game.verify()['revision'], 2)


if __name__ == '__main__':
    unittest.main()
