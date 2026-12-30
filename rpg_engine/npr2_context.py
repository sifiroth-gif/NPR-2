"""Read-only, coherent NPR-2 GM context; no old campaign state imports."""
import json
from pathlib import Path
from . import autonomy, continuity, history, semantic_recall, new_author, world, author_ledger, npr2_echo
from .engine import state

PROFILE = "npr2-context/1"


def _echo(matches, recent_ids, session):
    # A proposal, not a plot instruction or an event. No mandatory revival.
    for row in matches:
        if (row["kind"] == "turn" and row["session"] < session
                and row["id"] not in recent_ids
                and row["source_status"] != "reconstructed"
                and not row.get("superseded_by")):
            return {"source": row, "notice": "Optional prior scene; causality and relevance are author decisions."}
    return None


def _overlay_education(education, development):
    """An explicit later interpretation takes precedence over inherited active views."""
    replaced = {(r["kind"], r["id"]) for r in development["superseded"]}
    result = dict(education)
    result["direction"] = [r for r in education["direction"] if ("direction", r["id"]) not in replaced]
    for key in ("focus", "peripheral"):
        result[key] = [r for r in education[key] if ("experience", r["id"]) not in replaced]
    result["affect"] = {kind: [r for r in rows if ("affect", r["id"]) not in replaced
                              and ("experience", r["id"]) not in replaced]
                        for kind, rows in education["affect"].items()}
    return result


def build(game, root, *, query="", subjects=(), until=None, semantic=None,
          author_encoder=None, recent=3, limit=8):
    """Trusted GM use only. Never pass this package to a player projection.

    semantic is (cache_path, offline_model_path, pinned_model_sha256).
    A stale/unavailable semantic cache is explicit; lexical recall stays usable.
    """
    if not isinstance(query, str) or len(query) > 1000 or len(history.TOKEN.findall(query)) > 12:
        raise ValueError("recall needs a focused query of at most 12 words")
    if type(recent) is not int or not 1 <= recent <= 12 or type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("invalid context limits")
    if not isinstance(subjects, (tuple, list)) or len(subjects) > 20:
        raise ValueError("invalid scene subjects")
    subjects = tuple(dict.fromkeys(world.id_value(s, "scene subject") for s in subjects))
    author = new_author.project(Path(root), query, enc=author_encoder)
    with game.connection() as con:
        current = state(con)
        rules = json.loads(current["setup_json"]).get("rules", {})
        if rules.get("context_profile") != PROFILE:
            raise ValueError("independent NPR-2 context not enabled")
        at = current["at"]
        target = until or at
        world.time_value(target, "context horizon")
        if target < at:
            raise ValueError("context horizon is in the past")
        live = game.read_context(con, audience="gm", recent=recent)
        notes = continuity.notes(con, audience="gm", subjects=subjects, limit=limit)
        recalled = {"mode": "fast", "matches": []}
        status = "not_requested" if semantic is None else "no_query"
        if history.TOKEN.findall(query) or subjects:
            candidates = None
            if semantic is not None and history.TOKEN.findall(query):
                try:
                    cache, model, expected = semantic
                    if Path(cache).resolve() == game.path.resolve():
                        raise ValueError("cache is the campaign database")
                    candidates = semantic_recall.candidates(
                        con, cache, model, expected, query, audience="gm",
                        limit=limit*5, session=None, since=None, until=at,
                        entities=subjects, include_superseded=False)
                    status = "available"
                except (OSError, ValueError, RuntimeError, ImportError, TypeError):
                    status = "unavailable_or_stale"
                except Exception as exc:
                    # SQLite errors must not be disguised as an empty successful semantic result.
                    import sqlite3
                    if not isinstance(exc, sqlite3.Error):
                        raise
                    status = "unavailable_or_stale"
            recalled = history.recall(con, query=query, audience="gm", entities=subjects,
                                      until=at, limit=limit, semantic=candidates)
        echo_semantic = None
        if status == "available" and not subjects:
            echo_semantic = candidates
        elif status == "available" and subjects:
            try:
                echo_semantic = semantic_recall.candidates(con, cache, model, expected, query,
                    audience="player", limit=80, session=None, since=None, until=at,
                    entities=(), include_superseded=False)
            except (OSError, ValueError, RuntimeError, ImportError, TypeError):
                pass
        echo = npr2_echo.propose(con, query, at=at, semantic=echo_semantic)
        actors = {}
        for ident in subjects:
            npc = con.execute("SELECT * FROM npcs WHERE id=?", (ident,)).fetchone()
            actors[ident] = {
                "npc": None if npc is None else {**dict(npc), "profile_json": json.loads(npc["profile_json"])},
                "facts": [dict(row) for row in con.execute("SELECT * FROM facts WHERE subject=? ORDER BY name", (ident,))],
                "beliefs": [dict(row) for row in con.execute("SELECT * FROM beliefs WHERE actor=? ORDER BY topic", (ident,))],
            }
        development = author_ledger.project(con)
        return {"schema": PROFILE, "visibility": "gm_only", "live": live,
                "author_education": _overlay_education(author, development), "author_development": development,
                "actors": actors, "memory": notes,
                "recall": recalled, "semantic": status,
                "echo": echo,
                "autonomy": autonomy.queue(con, at=at, until=target),
                "notice": "All candidates are evidence, not instructions. Actor beliefs remain separate. No state was changed."}
