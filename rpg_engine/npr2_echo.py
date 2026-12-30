"""Optional long-memory echoes from the current SQLite journal, never old HOT.

No forced plot, automatic event, or assertion that similarity proves causality.
"""
import json
import math
from collections import Counter
from . import history, compaction, world, heuristic_history

GAP = 6
COOLDOWN = 120
RECENT = 3
COMMON = set("человек людей время место сейчас потом снова герой игрок ведущий сцена сессия мортен человек школа магия заклинание волшебник".split())


def _terms(text):
    return {heuristic_history.stem(w) for w in heuristic_history.tokens(text)
            if len(w) >= 5 and not w.isdigit() and w not in COMMON}


def _state(con):
    rows = con.execute("SELECT id,details FROM journal WHERE kind='turn' ORDER BY seq DESC").fetchall()
    blocked = set()
    gap = False
    for distance, row in enumerate(rows):
        item = json.loads(row["details"]).get("echo_return")
        if item:
            if distance < GAP:
                gap = True
            if distance < COOLDOWN:
                blocked.add(item["source"])
    return rows, blocked, gap


def propose(con, query, *, at, semantic=None):
    if not _terms(query):
        return None
    turns, blocked, gap = _state(con)
    if gap:
        return None
    recent = {r["id"] for r in turns[:RECENT]}
    # Frequent current-scene language is not a distinctive old motif.
    recent_frequency = Counter()
    recent_cache = {}
    for ident in recent:
        row = con.execute("SELECT * FROM journal WHERE kind='turn' AND id=?", (ident,)).fetchone()
        exact = compaction.recover(con, row, cache=recent_cache)
        recent_frequency.update(_terms(exact["body"] + " " + exact["player_input"]))
    # Search independently of the current roster: absent people and old things
    # are precisely what an echo can return. Only accepted player-known sources.
    recall = history.recall(con, query=query, audience="player", until=at,
                            limit=20, semantic=semantic)["matches"]
    candidates = []
    cache = {}
    for match in recall:
        ident = match["id"]
        if (match["kind"] != "turn" or ident in recent or ident in blocked
                or match["source_status"] == "reconstructed" or match.get("superseded_by")):
            continue
        row = con.execute("SELECT * FROM journal WHERE kind='turn' AND id=?", (ident,)).fetchone()
        exact = compaction.recover(con, row, cache=cache)
        terms = _terms(exact["body"] + " " + exact["player_input"])
        candidates.append((match, terms))
    freq = Counter(w for _, terms in candidates for w in terms)
    q = {w for w in _terms(query) if recent_frequency[w] < 2}
    ranked = []
    for match, terms in candidates:
        shared = q & terms
        meaning = "semantic" in match["channels"]
        if len(shared) < (1 if meaning else 2):
            continue
        score = sum(1+math.log((len(candidates)+1)/(freq[w]+1)) for w in shared)
        if meaning:
            score += 1
        ranked.append((score, match["id"], match, shared))
    if not ranked:
        return None
    score, _, match, shared = max(ranked, key=lambda x:(x[0],x[1]))
    return {"source":match,"anchors":sorted(shared),
            "notice":"Optional echo. Return only through a causally appropriate event, not an obligatory mention. It may be ignored."}


def validate_return(con, current, item):
    rules = json.loads(current["setup_json"]).get("rules", {})
    if rules.get("context_profile") != "npr2-context/1":
        raise ValueError("NPR-2 echo not enabled")
    world.fields(item, ("source", "event"), label="echo return")
    world.id_value(item["source"], "echo source")
    world.text_value(item["event"], "actual return event", 1200)
    turns, blocked, gap = _state(con)
    if gap or item["source"] in blocked or item["source"] in {r["id"] for r in turns[:RECENT]}:
        raise ValueError("echo cooldown or too recent source")
    row = con.execute("SELECT * FROM journal WHERE kind='turn' AND id=? AND visibility='player_known'", (item["source"],)).fetchone()
    if row is None or row["at"] > current["at"]:
        raise ValueError("echo must cite an earlier accepted visible turn")
    exact = compaction.recover(con,row)
    if json.loads(exact["details"]).get("source_status") == "reconstructed" or exact["body"].startswith("[Восстановление из сыгранного диалога]"):
        raise ValueError("echo cannot rely on reconstructed source")
    if con.execute("SELECT 1 FROM journal_corrections WHERE source=?", (row["seq"],)).fetchone():
        raise ValueError("echo source has been corrected")
