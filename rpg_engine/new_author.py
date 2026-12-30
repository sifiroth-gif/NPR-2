"""NPR-2 author education: explicit namespace, never a fictional cursor."""
import json
from pathlib import Path
from . import new_campaign, author_experience as exp, author_direction as direction
from . import author_attention as attention, author_affect as affect

NAMESPACE = "historical-author-education"


def project(root, query="", enc=None):
    root = Path(root)
    manifest = new_campaign.load_manifest(root)
    if manifest.get("repository") != new_campaign.REPOSITORY:
        raise ValueError("wrong author repository")
    snap = new_campaign.author_snapshot(root)
    memory, aims, feelings = (snap[k] for k in ("experience", "direction", "affect"))
    sources = []
    for note in memory["notes"]:
        sources.extend(exp.note_sources(note))
    for entry in aims["entries"]:
        for revision in entry["revisions"]:
            sources.extend(revision["sources"])
    for src in sources:
        if (src["commit"] != manifest["source_commit"]
                or not src["path"].startswith("campaigns/shiki/author/")):
            raise ValueError("source is outside inherited education namespace")
    # These are already abstracted author notes; never load the old game,
    # never create a fake Shiki turn cursor, never make them NPC beliefs.
    assoc = attention.search(memory, aims, query, cursor=None,
                             enc=enc, education=True)
    studies_path = root / "campaigns/new/author/LITERARY_STUDIES.json"
    studies = json.loads(studies_path.read_text(encoding="utf-8")) if studies_path.is_file() else {"schema":"npr2-literary-studies/1","notes":[]}
    if studies.get("schema") != "npr2-literary-studies/1" or not isinstance(studies.get("notes"), list):
        raise ValueError("invalid local literary studies")
    return {
        "literary_studies": studies["notes"],
        "namespace": NAMESPACE, "notice": snap["notice"], "core": snap["core"],
        "direction": direction.current(aims, memory, scope="writing"),
        "focus": assoc["focus"], "peripheral": assoc["peripheral"],
        "semantic": assoc["semantic"],
        "affect": affect.project(feelings, memory, cursor=None, education=True,
                                cues=[r["id"] for r in assoc["focus"]]),
    }
