"""Read-only readiness checks for the unstarted, independent NPR-2 campaign."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAFE_COMMANDS = frozenset({"template", "new-setting", "model-id"})
REPOSITORY = "sifiroth-gif/NPR-2"

def load_manifest(root=ROOT):
    path = Path(root) / "CAMPAIGN.json"
    if not path.is_file():
        raise ValueError("NPR-2 manifest missing")
    return json.loads(path.read_text(encoding="utf-8"))

def guard_cli(command, root=ROOT):
    # No manifest in the original upstream/legacy portable checkout.
    root = Path(root)
    if not (root / "CAMPAIGN.json").is_file():
        if (root / "campaigns/new/GM_CORE.md").exists():
            raise ValueError("NPR-2 manifest missing")
        return
    m = load_manifest(root)
    if m.get("repository") != REPOSITORY:
        raise ValueError("wrong campaign repository")
    if command not in SAFE_COMMANDS:
        raise ValueError("NPR-2 is not initialized; no game command until a verified runtime is installed")

def author_snapshot(root=ROOT):
    from . import author_experience, author_direction, author_affect
    root = Path(root)
    m = load_manifest(root)
    if m.get("author_path") != "campaigns/new/author":
        raise ValueError("unexpected author path")
    folder = root / m["author_path"]
    memory = author_experience.load(folder / "EXPERIENCE.json")
    direction = author_direction.load(folder / "DIRECTION.json", memory=memory)
    affect = author_affect.load(folder / "AFFECT.json", memory=memory)
    return {"core": (root / "campaigns/new/GM_CORE.md").read_text(encoding="utf-8"),
            "experience": memory, "direction": direction, "affect": affect,
            "notice": "Inherited author education, not canon or current game memory."}

def check(root=ROOT):
    from . import author_experience
    root = Path(root)
    m = load_manifest(root)
    expected = {"schema": "npr2-campaign/1", "repository": REPOSITORY,
                "campaign_id": "new", "status": "unconfigured", "started": False,
                "world": None, "player": None, "runtime": None,
                "game_state_branch": "game-state/new", "command_branch": "npr/chat",
                "legacy_paths_are_reference_only": True}
    for key, value in expected.items():
        if key not in m or m[key] != value or type(m[key]) is not type(value):
            raise ValueError("unexpected staging field: " + key)
    if any((root / p).exists() for p in ("campaign.sqlite", "recovery/TURN.json",
            "recovery/HOT.json", "archive", "memory", "NPR_REQUEST.json", "NPR_RESULT.json")):
        raise ValueError("unexpected live game artifact")
    workflows = {p.name for p in (root / ".github/workflows").glob("*") if p.is_file()}
    if workflows != {"npr2-staging.yml", "npr2-command.yml", "npr2-direct.yml"}:
        raise ValueError("unexpected active workflows: " + str(workflows))
    a = author_snapshot(root)
    sources = []
    for note in a["experience"]["notes"]:
        sources.extend(author_experience.note_sources(note))
    for entry in a["direction"]["entries"]:
        for revision in entry["revisions"]:
            sources.extend(revision["sources"])
    for src in sources:
        if src["commit"] != m["source_commit"] or not src["path"].startswith("campaigns/shiki/author/"):
            raise ValueError("not a historical author source")
        if not author_experience.source_matches(src, (root / src["path"]).read_bytes()):
            raise ValueError("historical author source hash mismatch")
    return {"ok": True, "status": m["status"], "started": False,
            "runtime": None, "author_notes": len(a["experience"]["notes"]),
            "author_interests": len(a["direction"]["entries"]),
            "affect_entries": len(a["affect"]["entries"]),
            "active_workflows": sorted(workflows)}

def main():
    print(json.dumps(check(), ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
