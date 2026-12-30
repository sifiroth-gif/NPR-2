"""Private, source-linked author development, separate from world facts."""
import json
from . import compaction, world

PROFILE = "npr2-context/1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS npr2_author_reviews (
    session INTEGER PRIMARY KEY REFERENCES sessions(number),
    revision INTEGER NOT NULL,
    previous TEXT,
    digest TEXT NOT NULL UNIQUE,
    body TEXT NOT NULL
)
"""
KINDS = {"experience", "direction", "affect"}


def enabled(current):
    return json.loads(current["setup_json"]).get("rules", {}).get("context_profile") == PROFILE


def _exists(con):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='npr2_author_reviews'").fetchone() is not None


def source(con, turn_id):
    """Stable hash of the accepted words, including after compaction."""
    world.id_value(turn_id, "author source turn")
    stored = con.execute("SELECT * FROM journal WHERE kind='turn' AND id=?", (turn_id,)).fetchone()
    if stored is None:
        raise ValueError("author source is not an accepted turn")
    row = compaction.recover(con, stored)
    details = json.loads(row["details"])
    if details.get("source_status") == "reconstructed" or row["body"].startswith("[Восстановление из сыгранного диалога]"):
        raise ValueError("reconstructed scene cannot be exact author evidence")
    return {"turn": turn_id, "sha256": world.sha_json([row["player_input"], row["body"]])}


def _validate(con, review, previous, current):
    world.fields(review, ("previous", "changes"), label="author review")
    if review["previous"] != previous:
        raise ValueError("author review needs latest digest (or null for first review)")
    keys = set()
    for change in world.sequence(review["changes"], "author changes", 32):
        world.fields(change, ("kind", "id", "status", "text", "basis", "sources"), label="author change")
        if change["kind"] not in KINDS or change["status"] not in ("current", "withdrawn"):
            raise ValueError("invalid author change")
        ident = world.id_value(change["id"], "author change id")
        key = (change["kind"], ident)
        if key in keys:
            raise ValueError("duplicate author change")
        keys.add(key)
        world.text_value(change["text"], "author change text", 3000)
        world.text_value(change["basis"], "author change basis", 1500)
        seen = set()
        for ref in world.sequence(change["sources"], "author sources", 16):
            world.fields(ref, ("turn", "sha256"), label="author source")
            if ref != source(con, ref["turn"]) or ref["turn"] in seen:
                raise ValueError("author source mismatch or duplicate")
            seen.add(ref["turn"])
        # Reflections or study need no invented turn source; basis describes
        # their actual grounds. A factual game claim still needs game evidence.
    world.json_value(review)


def record_close(con, current, review):
    """Called inside the same transaction as exact session export and closure."""
    if not enabled(current):
        if review is not None:
            raise ValueError("author review is not enabled for this campaign")
        return None
    if review is None:
        raise ValueError("NPR-2 requires an explicit author review; empty changes are valid")
    con.execute(SCHEMA)
    latest = con.execute("SELECT digest FROM npr2_author_reviews ORDER BY session DESC LIMIT 1").fetchone()
    previous = latest[0] if latest else None
    _validate(con, review, previous, current)
    body = world.canonical(review)
    digest = world.sha_json([current["session"], current["revision"], review])
    con.execute("INSERT INTO npr2_author_reviews VALUES (?,?,?,?,?)",
                (current["session"], current["revision"], previous, digest, body))
    return digest


def verify_retry(con, current, number, review):
    if not enabled(current):
        if review is not None:
            raise ValueError("author review is not enabled for this campaign")
        return None
    if not _exists(con):
        raise ValueError("missing NPR-2 author closure record")
    row = con.execute("SELECT * FROM npr2_author_reviews WHERE session=?", (number,)).fetchone()
    if row is None:
        raise ValueError("missing NPR-2 author closure record")
    if review is not None and world.canonical(review) != row["body"]:
        raise ValueError("session already closed with a different author review")
    return row["digest"]


def project(con):
    """Verify the revision chain and return the latest non-withdrawn meanings.

    No automatic appraisal or decay. Historical reviews remain in SQLite.
    This is author-only, not a world fact, a directive, or actor knowledge.
    """
    if not _exists(con):
        return {"latest": None, "current": [], "superseded": [], "reviews": 0}
    latest, values, count = None, {}, 0
    for row in con.execute("SELECT * FROM npr2_author_reviews ORDER BY session"):
        data = json.loads(row["body"])
        if (row["previous"] != latest or data["previous"] != latest or
                row["digest"] != world.sha_json([row["session"], row["revision"], data])):
            raise ValueError("broken author review chain")
        for change in data["changes"]:
            key = (change["kind"], change["id"])
            values[key] = {**change, "session": row["session"], "review": row["digest"]}
        latest = row["digest"]
        count += 1
    return {"latest": latest, "current": [v for v in values.values() if v["status"] == "current"],
            "superseded": [{"kind": k, "id": i} for k, i in values], "reviews": count}
