"""Derived live memory for NPR-2. Never writes the authoritative game branch.

The confirmed SQLite journal is the source. NEXT and E5 are reproducible
projections, published together with a cursor and diagnostics on memory/new.
"""
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from . import git_state as gs, history, new_campaign, npr2_transport, npr2_worker
from . import semantic_recall, world, compaction
from .engine import Campaign, public_entry

MEMORY = "refs/heads/memory/new"
CACHE = "recovery/semantic.sqlite"
NEXT = "recovery/NEXT.json"
CHECKS = "recovery/CHECKS.json"


def fold(code_root, *, remote=npr2_transport.REMOTE, synthetic=False, model=None):
    code_root = Path(code_root).resolve()
    if synthetic:
        if "://" in str(remote) or not Path(remote).is_dir():
            raise ValueError("synthetic fold requires a local repository")
    else:
        if (remote != npr2_transport.REMOTE
                or os.getenv("GITHUB_REPOSITORY") != new_campaign.REPOSITORY):
            raise ValueError("wrong production repository")
        m = new_campaign.load_manifest(code_root)
        if (m.get("status"), m.get("started"), m.get("game_state_branch")) != (
                "active", True, npr2_transport.STATE):
            raise ValueError("campaign not active")
    with tempfile.TemporaryDirectory(prefix="npr2-fold-") as temp:
        root = Path(temp)
        gs.git(root, "init", "--quiet")
        # Independent fold job is serialized with other folds. It can overlap
        # command intake, so this is a coherent, possibly slightly older snapshot.
        state_head = gs.fetch_state(root, remote, gs.state_ref(root, npr2_transport.STATE))
        if not state_head:
            raise ValueError("missing game state")
        info = gs.read_state(root, state_head, root / gs.DATABASE)
        game = Campaign(root / gs.DATABASE)
        if info["campaign_id"] != "new":
            raise ValueError("foreign campaign")
        previous = gs.fetch_state(root, remote, MEMORY)
        old = {}
        cache = root / CACHE
        cache.parent.mkdir(parents=True, exist_ok=True)
        for ref in (previous, state_head):
            if not ref:
                continue
            paths = gs.git(root, "ls-tree", "-r", "--name-only", ref).decode().splitlines()
            if ref == previous and NEXT in paths:
                old = json.loads(gs.git(root, "show", f"{ref}:{NEXT}"))
                if old["instance"] != info["instance"]:
                    raise ValueError("foreign memory instance")
                if old["revision"] > info["revision"]:
                    raise ValueError("refusing to regress memory cursor")
            if not cache.exists() and CACHE in paths:
                cache.write_bytes(gs.git(root, "show", f"{ref}:{CACHE}"))

        live = game.context(audience="gm", recent=3)
        latest = live["recent"][-1] if live["recent"] else {}
        subjects = latest.get("scene", {}).get("actors", [])
        # A default query for the active episode, not a prediction of the next
        # player input. Author can request a different focused context.
        words = history.TOKEN.findall(latest.get("player_input", ""))
        query = " ".join(list(dict.fromkeys(words))[:12])
        if not query:
            query = " ".join(history.TOKEN.findall(latest.get("location", ""))[:12])
        if (old.get("state_head") == state_head and old.get("semantic") == "available"
                and cache.exists() and model):
            # The prior projection already verified this immutable snapshot.
            return {"status": "current", "revision": info["revision"], "cursor": old.get("cursor")}
        semantic = encoder = None
        index = None
        errors = []
        if model:
            try:
                pin = semantic_recall.model_id(model)
                index = semantic_recall.build(game, cache, model, pin)
                semantic = (cache, model, pin)
                encoder = semantic_recall._encoder(model, pin)
            except (OSError, ValueError, RuntimeError, ImportError, sqlite3.Error) as e:
                errors.append("E5 build: " + type(e).__name__)
        else:
            errors.append("E5 model unavailable")
        context = game.npr2_context(code_root, query=query, subjects=subjects,
                                    semantic=semantic, author_encoder=encoder, recent=3, limit=8)
        if context["semantic"] == "unavailable_or_stale":
            errors.append("E5 query unavailable or stale")
        # Keep source-addressed event meanings available alongside the exact
        # scenes. Explicit remember records remain authored, not invented here.
        with game.connection() as con:
            recent_events = [public_entry(compaction.recover(con, r), "gm")
                             for r in reversed(con.execute(
                                 "SELECT * FROM journal WHERE kind='event' ORDER BY seq DESC LIMIT 12"
                             ).fetchall())]
            last_seq = con.execute("SELECT coalesce(max(seq),0) FROM journal").fetchone()[0]
        packet = {**context, "format": "npr2-next/1", "instance": info["instance"],
                  "revision": info["revision"], "generation": info["generation"],
                  "state_head": state_head, "cursor": latest.get("id"), "last_seq": last_seq,
                  "query": query, "recent_events": recent_events}
        checks = {"format": "npr2-fold-checks/1", "instance": info["instance"],
                  "revision": info["revision"], "generation": info["generation"],
                  "state_head": state_head, "cursor": packet["cursor"], "last_seq": last_seq,
                  "status": "degraded" if errors else "ok", "semantic": context["semantic"],
                  "index": index, "fold_errors": errors}
        for name, value in ((NEXT, packet), (CHECKS, checks)):
            (root / name).write_text(world.canonical(value)+"\n", encoding="utf-8")
        if previous:
            gs.git(root, "read-tree", previous)
        else:
            gs.git(root, "read-tree", "--empty")
        files = [NEXT, CHECKS]
        if cache.exists():
            files.append(CACHE)
        gs.git(root, "add", "-f", "--", *files)
        tree = gs.git(root, "write-tree").decode().strip()
        parents = ("-p", previous) if previous else ()
        commit = gs.git(root, "commit-tree", tree, *parents,
                        data=b"NPR-2 derived live memory\n").decode().strip()
        gs.git(root, "push", f"--force-with-lease={MEMORY}:{previous or ''}",
               "--", remote, f"{commit}:{MEMORY}")
        observed = gs.fetch_state(root, remote, MEMORY)
        if json.loads(gs.git(root, "show", f"{observed}:{CHECKS}")) != checks:
            raise ValueError("fold publication differs")
        return checks


def main():
    npr2_worker.git_credentials()
    root = Path(__file__).resolve().parents[1]
    model = os.getenv("NPR2_E5_MODEL")
    result = fold(root, model=Path(model) if model else None)
    print(json.dumps({k:result.get(k) for k in ("status", "revision", "cursor", "semantic", "fold_errors")}))
    if result["status"] == "degraded":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
