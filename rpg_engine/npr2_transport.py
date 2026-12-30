"""NPR-2 public fictional-state transport; atomic Git CAS and nonce receipts.

No scene generation, no init command, no model API. The only production remote
and branch are fixed; tests use a local bare remote via explicit synthetic mode.
"""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from . import git_state as gs, world, new_campaign, magic_rules, sessions
from .engine import Campaign, ConflictError
from .private_runtime import PROFILES

SCHEMA = "npr2-git/1"
REMOTE = "https://github.com/sifiroth-gif/NPR-2.git"
STATE = "game-state/new"
NONCE = re.compile(r"[A-Za-z0-9_-]{8,100}\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
OPS = {"context", "roll", "prepare", "confirm", "play", "reopen", "receipt", "close", "remember", "direct"}


def validate(request):
    world.fields(request, ("schema", "nonce", "base", "instance", "op", "payload"), label="command")
    if request["schema"] != SCHEMA or request["op"] not in OPS:
        raise ValueError("invalid NPR-2 command")
    for value, pattern in ((request["nonce"], NONCE), (request["base"], SHA)):
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise ValueError("invalid nonce or base")
    if not isinstance(request["instance"], str) or not re.fullmatch("[a-f0-9]{64}", request["instance"]):
        raise ValueError("invalid campaign instance")
    if not isinstance(request["payload"], dict):
        raise ValueError("invalid payload")


def dispatch(game, code_root, request, folder, *, semantic=None, author_encoder=None):
    op, p = request["op"], request["payload"]
    if op == "context":
        world.fields(p, (), ("query", "subjects", "until", "recent", "limit"), label=op)
        return game.npr2_context(code_root, **p, semantic=semantic, author_encoder=author_encoder)
    if op == "roll":
        world.fields(p, ("contract",), label=op)
        args = magic_rules.roll_request(p["contract"])
        return game.roll(**args) if args else magic_rules.resolve(p["contract"])
    if op == "prepare":
        world.fields(p, ("packet",), label=op)
        answer = game.prepare(p["packet"])
        return {k:v for k,v in answer.items() if k != "text" or answer["status"] == "confirmed"}
    if op in ("play", "direct"):
        # Both steps use the isolated working database. Neither is published
        # until execute() verifies the checkpoint and publishes one CAS receipt.
        if op == "direct":
            world.fields(p, ("packet", "predecessor"), label=op)
            if any(magic_rules.roll_request(c) is not None for c in p["packet"].get("magic_checks", [])):
                raise ValueError("uncertain magic requires the regular roll transport")
        else:
            world.fields(p, ("packet",), label=op)
        prepared = game.prepare(p["packet"])
        if prepared["status"] == "confirmed":
            return prepared
        return game.confirm(p["packet"]["id"], prepared["draft_sha"])
    if op in ("confirm", "reopen"):
        world.fields(p, ("turn_id", "draft_sha"), label=op)
        return getattr(game, op)(p["turn_id"], p["draft_sha"])
    if op == "receipt":
        world.fields(p, ("turn_id",), label=op)
        return game.entry("turn", p["turn_id"], audience="player")
    if op == "remember":
        world.fields(p, ("expected_revision", "event"), label=op)
        event = p["event"]
        if (not event.get("operations") or not event.get("based_on")
                or any(item.get("op") != "remember" for item in event["operations"])):
            raise ValueError("memory review requires source links and remember operations only")
        return game.record_review(event, p["expected_revision"])
    if op == "close":
        world.fields(p, ("expected_revision", "author_review"), label=op)
        with game.connection() as con:
            row = con.execute("SELECT session FROM session_exports WHERE revision=?", (p["expected_revision"],)).fetchone()
            number = row[0] if row else game.read_context(con, audience="player", recent=0)["session"]
        target = folder / "archive" / f"session-{number:03}.md"
        result = sessions.close(game, p["expected_revision"], target, author_review=p["author_review"])
        result["export"] = target.relative_to(folder).as_posix()
        return result
    raise ValueError("unsupported operation")


def execute(request, code_root, *, remote=REMOTE, synthetic=False, semantic_model=None):
    validate(request)
    code_root = Path(code_root).resolve()
    if synthetic:
        if "://" in str(remote) or not Path(remote).is_dir():
            raise ValueError("synthetic transport requires a local repository")
    else:
        if remote != REMOTE or os.getenv("GITHUB_REPOSITORY") != new_campaign.REPOSITORY:
            raise ValueError("wrong production repository")
        m = new_campaign.load_manifest(code_root)
        if (m.get("repository"), m.get("campaign_id"), m.get("status"), m.get("started"),
                m.get("game_state_branch"), m.get("runtime")) != (
                new_campaign.REPOSITORY, "new", "active", True, STATE, SCHEMA):
            raise ValueError("campaign not explicitly initialized for NPR-2 Git")
    digest = world.sha_json(request)
    receipt_path = "receipts/" + request["nonce"] + ".json"
    with tempfile.TemporaryDirectory(prefix="npr2-git-") as temp:
        root = Path(temp)
        gs.git(root, "init", "--quiet")
        ref = gs.state_ref(root, STATE)
        head = gs.fetch_state(root, str(remote), ref)
        if head is None:
            raise ValueError("missing initialized state")
        paths = gs.git(root, "ls-tree", "-r", "--name-only", head).decode().splitlines()
        if receipt_path in paths:
            saved = json.loads(gs.git(root, "show", f"{head}:{receipt_path}"))
            if saved["request_sha"] != digest or saved["instance"] != request["instance"]:
                raise ConflictError("nonce already belongs to another request")
            return saved
        predecessor = request["payload"].get("predecessor") if request["op"] == "direct" else None
        if predecessor is not None:
            if not isinstance(predecessor, str) or not NONCE.fullmatch(predecessor):
                raise ValueError("invalid direct predecessor")
            prior_path = "receipts/" + predecessor + ".json"
            if prior_path not in paths:
                raise ConflictError("direct predecessor has not been applied")
            prior = json.loads(gs.git(root, "show", f"{head}:{prior_path}"))
            current = json.loads(gs.git(root, "show", f"{head}:{gs.MANIFEST}"))
            if (prior["instance"] != request["instance"]
                    or prior["revision"] != current["revision"]
                    or prior["generation"] != current["generation"]
                    or prior["result"].get("status") != "confirmed"
                    or current["pending"]
                    or request["payload"]["packet"]["expected_revision"] != prior["revision"]):
                raise ConflictError("direct predecessor is not the latest unchanged confirmed state")
        elif head != request["base"]:
            raise ConflictError("state advanced; obtain current context; never replay with new nonce blindly")
        gs.git(root, "read-tree", head)
        before = root / ".git" / "before.sqlite"
        old = gs.read_state(root, head, before)
        game_path = root / gs.DATABASE
        gs.read_state(root, head, game_path)
        game = Campaign(game_path)
        rules = game.context(audience="player", recent=0)["campaign"]["rules"]
        if (old["instance"] != request["instance"] or old["campaign_id"] != "new"
                or any(rules.get(k) != v for k,v in PROFILES.items())):
            raise ValueError("wrong campaign instance or profiles")
        semantic = encoder = None
        semantic_failed = False
        cache_path = "recovery/semantic.sqlite"
        if semantic_model is not None and request["op"] == "context":
            from . import semantic_recall
            import sqlite3
            model, pin = semantic_model
            cache = root / cache_path
            cache.parent.mkdir(parents=True, exist_ok=True)
            # Reuse the independent fold index when it belongs to this instance.
            memory_head = gs.fetch_state(root, str(remote), "refs/heads/memory/new")
            if memory_head:
                memory_paths = gs.git(root, "ls-tree", "-r", "--name-only", memory_head).decode().splitlines()
                if cache_path in memory_paths and "recovery/NEXT.json" in memory_paths:
                    cursor = json.loads(gs.git(root, "show", f"{memory_head}:recovery/NEXT.json"))
                    if cursor.get("instance") == old["instance"] and cursor.get("revision", -1) <= old["revision"]:
                        cache.write_bytes(gs.git(root, "show", f"{memory_head}:{cache_path}"))
            if not cache.exists() and cache_path in paths:
                cache.write_bytes(gs.git(root, "show", f"{head}:{cache_path}"))
            try:
                semantic_recall.build(game, cache, model, pin)
                semantic = (cache, model, pin)
                encoder = semantic_recall._encoder(model, pin)
            except (OSError, ValueError, RuntimeError, ImportError, sqlite3.Error):
                semantic = encoder = None
                semantic_failed = True
        # Exact response is not released before successful CAS of database + receipt.
        answer = dispatch(game, code_root, request, root, semantic=semantic, author_encoder=encoder)
        if semantic_failed:
            answer["semantic"] = "unavailable_or_stale"
        snapshot = root / ".git" / "snapshot.sqlite"
        info = game.checkpoint(snapshot)
        info.pop("path")
        gs.require_prefix(before, snapshot)
        manifest = {"format": gs.FORMAT, **info}
        result = {"schema": SCHEMA, "nonce": request["nonce"], "request_sha": digest,
                  "instance": old["instance"], "revision": info["revision"],
                  "generation": info["generation"], "result": answer}
        os.replace(snapshot, game_path)
        (root / gs.MANIFEST).write_text(world.canonical(manifest)+"\n", encoding="utf-8")
        gs.git(root, "rm", "-rf", "--cached", "--ignore-unmatch", "--", gs.TRANSPORT)
        mirrored = gs.write_transport(root, manifest)
        path = root / receipt_path
        path.parent.mkdir()
        path.write_text(world.canonical(result)+"\n", encoding="utf-8")
        # Only known generated paths enter the state tree; no requests or secrets.
        additions = [gs.DATABASE, gs.MANIFEST, receipt_path]
        if mirrored:
            additions.append(gs.TRANSPORT)
        if semantic is not None:
            additions.append(cache_path)
        if (root / "archive").is_dir():
            additions.append("archive")
        gs.git(root, "add", "-f", "--", *additions)
        tree = gs.git(root, "write-tree").decode().strip()
        commit = gs.git(root, "commit-tree", tree, "-p", head, data=b"NPR-2 command receipt\n").decode().strip()
        gs.git(root, "push", f"--force-with-lease={ref}:{head}", "--", str(remote), f"{commit}:{ref}")
        # A concurrent newer commit is allowed only if it preserves this receipt.
        current = gs.fetch_state(root, str(remote), ref)
        observed = json.loads(gs.git(root, "show", f"{current}:{receipt_path}"))
        if observed != result:
            raise ConflictError("publication receipt differs")
        return observed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--code-root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    model = os.getenv("NPR2_E5_MODEL")
    pin = os.getenv("NPR2_E5_SHA256")
    if bool(model) != bool(pin):
        raise ValueError("incomplete model configuration")
    answer = execute(request, args.code_root, semantic_model=(Path(model), pin) if model else None)
    # Result is retrieved from Git receipt, never copy GM data into workflow logs.
    print(json.dumps({k:answer[k] for k in ("nonce","revision","generation")}))


if __name__ == "__main__":
    main()
