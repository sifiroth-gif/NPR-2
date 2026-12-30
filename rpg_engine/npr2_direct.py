"""Direct, durable turn inbox. GPT saves one CAS file; the worker folds it.

The JSON inbox carries up to three exact requests, including predecessors.
It is an authoritative record of submissions, not an unchecked SQLite snapshot.
"""
import json
import os
from pathlib import Path
import tempfile

from . import git_state as gs, npr2_transport as transport, npr2_worker
from . import new_campaign, world
from .engine import ConflictError

SCHEMA = "npr2-direct/1"
PATH = "recovery/TURN.json"


def validate(batch):
    world.fields(batch, ("schema", "instance", "anchor", "turns"), label="direct inbox")
    if batch["schema"] != SCHEMA or not isinstance(batch["instance"], str):
        raise ValueError("wrong direct inbox schema")
    anchor = batch["anchor"]
    world.fields(anchor, ("head", "revision"), label="direct anchor")
    if (not isinstance(anchor["head"], str) or not transport.SHA.fullmatch(anchor["head"])
            or type(anchor["revision"]) is not int or anchor["revision"] < 0):
        raise ValueError("invalid anchor")
    turns = batch["turns"]
    if not isinstance(turns, list) or len(turns) > 3:
        raise ValueError("direct lag limit is three turns")
    previous = None
    ids, nonces = set(), set()
    for i, request in enumerate(turns):
        transport.validate(request)
        if (request["op"] != "direct" or request["instance"] != batch["instance"]
                or request["base"] != anchor["head"]):
            raise ValueError("foreign direct request")
        p = request["payload"]
        world.fields(p, ("packet", "predecessor"), label="direct packet")
        packet = p["packet"]
        if (p["predecessor"] != previous
                or packet["expected_revision"] != anchor["revision"] + i
                or request["nonce"] in nonces or packet["id"] in ids):
            raise ConflictError("non-contiguous direct chain")
        if any(transport.magic_rules.roll_request(c) is not None
               for c in packet.get("magic_checks", [])):
            raise ValueError("uncertain magic requires the regular roll transport")
        previous = request["nonce"]
        nonces.add(previous)
        ids.add(packet["id"])
    return batch


def apply(batch, code_root, *, remote=transport.REMOTE, synthetic=False):
    validate(batch)
    if synthetic:
        if "://" in str(remote) or not Path(remote).is_dir():
            raise ValueError("synthetic direct requires a local repository")
    else:
        if (remote != transport.REMOTE
                or os.getenv("GITHUB_REPOSITORY") != new_campaign.REPOSITORY):
            raise ValueError("wrong production repository")
        m = new_campaign.load_manifest(code_root)
        if (m.get("status"), m.get("started"), m.get("runtime"),
                m.get("game_state_branch")) != ("active", True, transport.SCHEMA, transport.STATE):
            raise ValueError("campaign not active")
    if not batch["turns"]:
        # Deployment probe checks the actual anchor without changing the game.
        with tempfile.TemporaryDirectory(prefix="npr2-direct-probe-") as temp:
            root = Path(temp)
            gs.git(root, "init", "--quiet")
            head = gs.fetch_state(root, remote, gs.state_ref(root, transport.STATE))
            state = json.loads(gs.git(root, "show", f"{head}:{gs.MANIFEST}"))
            if (head != batch["anchor"]["head"] or state["instance"] != batch["instance"]
                    or state["revision"] != batch["anchor"]["revision"] or state["pending"]):
                raise ConflictError("probe anchor is stale")
            return {"status": "ready", "revision": state["revision"], "turns": 0}
    receipts = [transport.execute(r, code_root, remote=remote, synthetic=synthetic)
                for r in batch["turns"]]
    return {"status": "applied", "revision": receipts[-1]["revision"],
            "turns": len(receipts), "nonce": receipts[-1]["nonce"]}


def main():
    if os.getenv("GITHUB_REPOSITORY") != new_campaign.REPOSITORY:
        raise ValueError("wrong repository")
    npr2_worker.git_credentials()
    code_root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="npr2-direct-inbox-") as temp:
        root = Path(temp)
        gs.git(root, "init", "--quiet")
        head = gs.fetch_state(root, transport.REMOTE, npr2_worker.CHAT)
        batch = json.loads(gs.git(root, "show", f"{head}:{PATH}"))
    result = apply(batch, code_root)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
