"""One-time, separately authorized bootstrap of NPR-2's reserved state branch.

No startup occurs on import, staging, or a normal command. The manifest must
authorize the exact initial setup and nonce before this procedure can run.
"""
import json
import os
from pathlib import Path
import tempfile
from . import git_state as gs, new_campaign, world, npr2_transport as transport
from .engine import Campaign, ConflictError

SCHEMA = "npr2-bootstrap/1"
MARKER = {"schema":"npr2-staging/1","repository":new_campaign.REPOSITORY,
          "campaign_id":"new","status":"unconfigured","started":False,
          "turns":0,"world":None,"player":None,"runtime":None}


def execute(request, code_root, *, remote=transport.REMOTE, synthetic=False):
    world.fields(request, ("schema","nonce","base","setup"), label="bootstrap")
    if (request["schema"]!=SCHEMA or not isinstance(request["nonce"],str)
            or not transport.NONCE.fullmatch(request["nonce"])
            or not isinstance(request["base"],str) or not transport.SHA.fullmatch(request["base"])):
        raise ValueError("invalid bootstrap command")
    if synthetic:
        if "://" in str(remote) or not Path(remote).is_dir():
            raise ValueError("synthetic bootstrap requires local Git")
    elif remote!=transport.REMOTE or os.getenv("GITHUB_REPOSITORY")!=new_campaign.REPOSITORY:
        raise ValueError("wrong production repository")
    manifest = new_campaign.load_manifest(code_root)
    setup = request["setup"]
    if not isinstance(setup,dict) or not isinstance(setup.get("rules"),dict):
        raise ValueError("invalid setup")
    digest=world.sha_json(request)
    if (manifest.get("repository"),manifest.get("campaign_id"),manifest.get("runtime"),
            manifest.get("game_state_branch"),manifest.get("start_nonce"),manifest.get("setup_sha256"),
            manifest.get("player")) != (new_campaign.REPOSITORY,"new",transport.SCHEMA,transport.STATE,
            request["nonce"],world.sha_json(setup),setup.get("player")):
        raise ValueError("bootstrap not authorized for this exact initial setup")
    mode=(manifest.get("status"),manifest.get("started"))
    if mode not in (("initializing",False),("active",True)) or not manifest.get("world"):
        raise ValueError("explicit startup authorization required")
    if setup.get("id")!="new" or any(setup["rules"].get(k)!=v for k,v in transport.PROFILES.items()):
        raise ValueError("wrong initial campaign or profiles")
    receipt_path="receipts/"+request["nonce"]+".json"
    with tempfile.TemporaryDirectory(prefix="npr2-bootstrap-") as temp:
        root=Path(temp); gs.git(root,"init","--quiet")
        ref=gs.state_ref(root,transport.STATE)
        head=gs.fetch_state(root,str(remote),ref)
        if not head: raise ValueError("reserved state branch missing")
        paths=gs.git(root,"ls-tree","-r","--name-only",head).decode().splitlines()
        if receipt_path in paths:
            result=json.loads(gs.git(root,"show",f"{head}:{receipt_path}"))
            if result.get("request_sha")!=digest or result.get("schema")!=SCHEMA:
                raise ConflictError("bootstrap nonce already used")
            return result
        if mode!=("initializing",False) or head!=request["base"]:
            raise ConflictError("startup marker or authorization changed")
        if set(paths)!={"NPR_STATUS.json","README.md"}:
            raise ConflictError("refusing to overwrite an existing state")
        if json.loads(gs.git(root,"show",f"{head}:NPR_STATUS.json"))!=MARKER:
            raise ValueError("unexpected startup marker")
        gs.git(root,"read-tree",head)
        game=Campaign.create(root/gs.DATABASE,setup)
        info=game.verify()
        state_manifest={"format":gs.FORMAT,**info,"sha256":gs.file_sha256(game.path)}
        (root/gs.MANIFEST).write_text(world.canonical(state_manifest)+"\n",encoding="utf-8")
        mirrored=gs.write_transport(root,state_manifest)
        result={"schema":SCHEMA,"nonce":request["nonce"],"request_sha":digest,
                "instance":info["instance"],"revision":info["revision"],"generation":info["generation"],
                "status":"initialized","turns":0}
        path=root/receipt_path;path.parent.mkdir()
        path.write_text(world.canonical(result)+"\n",encoding="utf-8")
        (root/"NPR_STATUS.json").write_text(world.canonical({
            "schema":"npr2-state/1","repository":new_campaign.REPOSITORY,"campaign_id":"new",
            "status":"initialized","instance":info["instance"],"runtime":transport.SCHEMA})+"\n",encoding="utf-8")
        add=[gs.DATABASE,gs.MANIFEST,receipt_path,"NPR_STATUS.json"]
        if mirrored:add.append(gs.TRANSPORT)
        gs.git(root,"add","-f","--",*add)
        tree=gs.git(root,"write-tree").decode().strip()
        commit=gs.git(root,"commit-tree",tree,"-p",head,data=b"Initialize authorized NPR-2 state\n").decode().strip()
        gs.git(root,"push",f"--force-with-lease={ref}:{head}","--",str(remote),f"{commit}:{ref}")
        latest=gs.fetch_state(root,str(remote),ref)
        observed=json.loads(gs.git(root,"show",f"{latest}:{receipt_path}"))
        if observed!=result: raise ConflictError("initialization receipt differs")
        return observed
