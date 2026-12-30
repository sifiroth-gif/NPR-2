"""NPR-2 GitHub Actions command intake: reads data from npr/chat, code from main.

Staging probe only checks command delivery and receipt publication; no campaign
creation, roll, scene, SQLite state or generation. Live commands require the
active manifest in npr2_transport.execute.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import tempfile
from . import git_state as gs, new_campaign, world, npr2_transport

CHAT = "refs/heads/npr/chat"
PROBE = "NPR_PROBE.json"
RESULT = "NPR_PROBE_RESULT.json"


def git_credentials():
    token = os.environ.get("NPR2_GITHUB_TOKEN")
    if not token:
        raise ValueError("missing scoped workflow credential")
    header = "AUTHORIZATION: basic " + base64.b64encode(("x-access-token:" + token).encode()).decode()
    # Do not place the credential in a URL, a Git file or command logs.
    os.environ["GIT_CONFIG_COUNT"] = "1"
    os.environ["GIT_CONFIG_KEY_0"] = "http.https://github.com/sifiroth-gif/NPR-2.git.extraheader"
    os.environ["GIT_CONFIG_VALUE_0"] = header
    os.environ.update(GIT_AUTHOR_NAME="NPR-2", GIT_AUTHOR_EMAIL="npr2@users.noreply.github.com",
                      GIT_COMMITTER_NAME="NPR-2", GIT_COMMITTER_EMAIL="npr2@users.noreply.github.com")


def read_probe(root, head):
    request = json.loads(gs.git(root,"show",f"{head}:{PROBE}"))
    world.fields(request, ("schema","nonce"), label="probe")
    if request["schema"] != "npr2-probe/1" or not isinstance(request["nonce"],str) or not npr2_transport.NONCE.fullmatch(request["nonce"]):
        raise ValueError("invalid probe")
    return request


def publish_probe(root, remote, head):
    request = read_probe(root, head)
    result = {"schema":"npr2-probe/1","nonce":request["nonce"],"request_sha":world.sha_json(request),
              "status":"ok","game_started":False}
    paths = gs.git(root,"ls-tree","-r","--name-only",head).decode().splitlines()
    if RESULT in paths and json.loads(gs.git(root,"show",f"{head}:{RESULT}")) == result:
        return result
    gs.git(root,"read-tree",head)
    (root/RESULT).write_text(world.canonical(result)+"\n",encoding="utf-8")
    gs.git(root,"add","-f","--",RESULT)
    tree = gs.git(root,"write-tree").decode().strip()
    commit = gs.git(root,"commit-tree",tree,"-p",head,data=b"NPR-2 staging probe receipt\n").decode().strip()
    gs.git(root,"push",f"--force-with-lease={CHAT}:{head}","--",remote,f"{commit}:{CHAT}")
    latest = gs.fetch_state(root,remote,CHAT)
    if json.loads(gs.git(root,"show",f"{latest}:{RESULT}")) != result:
        raise ValueError("probe receipt publication failed")
    return result


def work(code_root):
    if os.getenv("GITHUB_REPOSITORY") != new_campaign.REPOSITORY:
        raise ValueError("wrong repository")
    manifest = new_campaign.load_manifest(code_root)
    git_credentials()
    remote = npr2_transport.REMOTE
    with tempfile.TemporaryDirectory(prefix="npr2-intake-") as temp:
        root = Path(temp)
        gs.git(root,"init","--quiet")
        head = gs.fetch_state(root,remote,CHAT)
        if head is None:
            raise ValueError("missing command branch")
        paths = gs.git(root,"ls-tree","-r","--name-only",head).decode().splitlines()
        if manifest.get("started") is False and manifest.get("status") == "unconfigured":
            if "NPR_REQUEST.json" in paths:
                raise ValueError("live command forbidden during staging")
            if PROBE not in paths:
                return {"status":"no_probe"}
            return publish_probe(root,remote,head)
        if "NPR_REQUEST.json" not in paths:
            raise ValueError("no live command")
        request = json.loads(gs.git(root,"show",f"{head}:NPR_REQUEST.json"))
    from . import npr2_bootstrap
    if request.get("schema") == npr2_bootstrap.SCHEMA:
        result = npr2_bootstrap.execute(request, code_root)
        return {k:result[k] for k in ("nonce","revision","generation")}
    model = os.getenv("NPR2_E5_MODEL")
    semantic = None
    if model:
        # Only the locally verified pinned model directory chosen by the workflow.
        from . import semantic_recall
        semantic=(Path(model),semantic_recall.model_id(model))
    result=npr2_transport.execute(request,code_root,semantic_model=semantic)
    return {k:result[k] for k in ("nonce","revision","generation")}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code-root",type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args()
    print(json.dumps(work(args.code_root),ensure_ascii=False))


if __name__=="__main__":
    main()
