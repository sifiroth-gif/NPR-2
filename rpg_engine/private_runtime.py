"""Owner-only local host adapter for the independent NPR-2 SQLite runtime.

No network listener, no campaign initialization, no public Git transport.
The authenticated host (not the request) selects the database and instance.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

SCHEMA = 'npr2-private/1'
PROFILES = {'magic_profile': 'npr2-magic/1', 'context_profile': 'npr2-context/1'}
HEX = re.compile(r'[0-9a-f]{64}\Z')
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')


def _private(path, *, directory):
    p = Path(path).absolute()
    if p.is_symlink() or p.resolve() != p:
        raise ValueError('symlinked or noncanonical private path')
    for ancestor in (p, *p.parents):
        if (ancestor / '.git').exists() or (ancestor / '.git').is_symlink():
            raise ValueError('private state must be outside Git worktrees')
    info = p.stat()
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError('state must be owner-only (directory 0700, file 0600)')
    return p


def private_database(root):
    root = _private(root, directory=True)
    return _private(root / 'campaign.sqlite', directory=False)


def _sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys() or set(value) - set(required) - set(optional):
        raise ValueError('invalid request fields')


def _id(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ValueError('invalid identifier')
    return value


def _digest(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise ValueError('invalid digest')
    return value


def _revision(value):
    if type(value) is not int or not 0 <= value < 2**63 - 1:
        raise ValueError('invalid revision')
    return value


def _private_subdir(root, name):
    p = root / name
    p.mkdir(mode=0o700, exist_ok=True)
    return _private(p, directory=True)


class Host:
    """Trusted GM-only adapter. Authentication and durable hosting are external."""
    def __init__(self, root, code_root, instance, *, campaign_id='new', game_factory=None):
        self.root = _private(root, directory=True)
        self.code_root = Path(code_root).resolve()
        self.instance = _digest(instance)
        self.campaign_id = _id(campaign_id)
        if game_factory is None:
            from .engine import Campaign
            game_factory = Campaign
        self.game = game_factory(private_database(self.root))
        self._verify()

    def _verify(self):
        info = self.game.verify()
        if (info.get('instance') != self.instance or info.get('campaign_id') != self.campaign_id
                or info.get('ok') is not True):
            raise ValueError('unexpected campaign instance')
        context = self.game.context(audience='player', recent=0)
        rules = context['campaign'].get('rules', {})
        if any(rules.get(key) != value for key, value in PROFILES.items()):
            raise ValueError('independent runtime profiles required')
        return info

    def dispatch(self, request):
        _fields(request, ('schema', 'instance', 'op', 'payload'))
        if request['schema'] != SCHEMA or request['instance'] != self.instance:
            raise ValueError('wrong transport schema or instance')
        self._verify()
        op, p = request['op'], request['payload']
        if op == 'context':
            _fields(p, (), ('query', 'subjects', 'until', 'recent', 'limit'))
            # Host-side model/cache configuration belongs in a future authenticated adapter.
            return self.game.npr2_context(self.code_root, **p)
        if op == 'roll':
            _fields(p, ('contract',))
            from .magic_rules import roll_request, resolve
            args = roll_request(p['contract'])
            if args is None:
                return resolve(p['contract'])
            return self.game.roll(**args)
        if op == 'prepare':
            _fields(p, ('packet',))
            receipt = self.game.prepare(p['packet'])
            if receipt['status'] == 'confirmed':
                return receipt
            # Draft prose must not be published as an accepted scene.
            return {k: v for k, v in receipt.items() if k != 'text'}
        if op == 'confirm':
            _fields(p, ('turn_id', 'draft_sha'))
            return self.game.confirm(_id(p['turn_id']), _digest(p['draft_sha']))
        if op == 'reopen':
            _fields(p, ('turn_id', 'draft_sha'))
            return self.game.reopen(_id(p['turn_id']), _digest(p['draft_sha']))
        if op == 'receipt':
            _fields(p, ('turn_id',))
            return self.game.entry('turn', _id(p['turn_id']), audience='player')
        if op == 'close':
            _fields(p, ('expected_revision', 'author_review'))
            from . import sessions
            revision = _revision(p['expected_revision'])
            # Revision identifies the original closure, including on retry.
            # No caller-controlled path or export of GM-only records.
            with self.game.connection() as con:
                row = con.execute('SELECT session FROM session_exports WHERE revision=?', (revision,)).fetchone()
                number = row[0] if row else self.game.read_context(con, audience='player', recent=0)['session']
            folder = _private_subdir(self.root, 'archive')
            target = folder / f'session-{number:03}.md'
            if target.is_symlink():
                raise ValueError('symlinked archive')
            return sessions.close(self.game, revision, target, author_review=p['author_review'])
        if op == 'checkpoint':
            _fields(p, ())
            return self.checkpoint()
        raise ValueError('unsupported operation')

    def checkpoint(self):
        """Immutable snapshot, with verification and no overwrite of a prior file."""
        import tempfile
        folder = _private_subdir(self.root, 'checkpoints')
        with tempfile.TemporaryDirectory(prefix='.snapshot-', dir=folder) as temp:
            candidate = Path(temp) / 'campaign.sqlite'
            info = self.game.checkpoint(candidate)
            if info.get('instance') != self.instance or info.get('campaign_id') != self.campaign_id:
                raise ValueError('wrong checkpoint instance')
            digest = _sha(candidate)
            if info.get('sha256') != digest:
                raise ValueError('checkpoint checksum mismatch')
            os.chmod(candidate, 0o600)
            target = folder / (digest + '.sqlite')
            try:
                os.link(candidate, target)
            except FileExistsError:
                _private(target, directory=False)
                if _sha(target) != digest:
                    raise ValueError('existing checkpoint checksum mismatch')
            return {**{k: v for k, v in info.items() if k != 'path'}, 'checkpoint': target.name}


def restore_checkpoint(source_root, target_root, digest, instance, revision, generation,
                       *, campaign_id='new', game_factory=None):
    """Restore an explicitly pinned snapshot into an EMPTY private destination.

    Never rewinds or replaces an existing active campaign. Operator must identify
    the trusted latest receipt; the hash alone does not establish recency.
    """
    import shutil
    import tempfile
    src = _private(source_root, directory=True)
    dst = _private(target_root, directory=True)
    digest, instance = _digest(digest), _digest(instance)
    revision, generation = _revision(revision), _revision(generation)
    if any(dst.iterdir()):
        raise ValueError('restore destination must be empty')
    candidate = _private(src / 'checkpoints' / (digest + '.sqlite'), directory=False)
    if _sha(candidate) != digest:
        raise ValueError('checkpoint checksum mismatch')
    if game_factory is None:
        from .engine import Campaign
        game_factory = Campaign
    with tempfile.TemporaryDirectory(prefix='.restore-', dir=dst) as temp:
        copied = Path(temp) / 'campaign.sqlite'
        shutil.copyfile(candidate, copied)
        os.chmod(copied, 0o600)
        if _sha(copied) != digest:
            raise ValueError('copied checkpoint checksum mismatch')
        game = game_factory(copied)
        info = game.verify()
        if (info.get('instance'), info.get('campaign_id'), info.get('revision'), info.get('generation')) != (
                instance, campaign_id, revision, generation) or info.get('ok') is not True:
            raise ValueError('checkpoint does not match pinned receipt')
        rules = game.context(audience='player', recent=0)['campaign'].get('rules', {})
        if any(rules.get(key) != value for key, value in PROFILES.items()):
            raise ValueError('independent runtime profiles required')
        os.link(copied, dst / 'campaign.sqlite')
    return info


def main():
    import argparse
    import sys
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True)
    parser.add_argument('--instance', required=True)
    parser.add_argument('--campaign-id', default='new')
    parser.add_argument('--code-root', default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    os.umask(0o077)
    # CLI is only for the owner on a trusted host. No API credentials in JSON.
    request = json.load(sys.stdin)
    host = Host(args.root, args.code_root, args.instance, campaign_id=args.campaign_id)
    print(json.dumps(host.dispatch(request), ensure_ascii=False))


if __name__ == '__main__':
    main()
