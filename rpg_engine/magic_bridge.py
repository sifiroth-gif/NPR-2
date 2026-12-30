"""Opt-in transaction bridge for magic contracts, with no campaign-specific data."""
import json
from . import magic_rules as magic

PROFILE = "npr2-magic/1"


def verify_turn(con, current, packet):
    """Verify on the transaction connection during prepare AND confirm.

    The caller records returned evidence only in the GM journal projection.
    No extra database, roll generation, automatic world changes or commit here.
    """
    rules = json.loads(current["setup_json"]).get("rules", {})
    if rules.get("magic_profile") != PROFILE:
        if "magic_checks" in packet:
            raise ValueError("magic profile is not enabled")
        return None
    checks = packet.get("magic_checks")
    if not isinstance(checks, list) or len(checks) > 100:
        raise ValueError("explicit magic checks list required (max 100)")
    if current["revision"] != packet["expected_revision"]:
        raise ValueError("stale magic turn revision")

    # Read the authoritative dice records, never trust caller-provided results.
    recorded = {}
    for turn_id, check_id, revision, spec, result in con.execute(
            "SELECT turn_id, check_id, base_revision, spec, result FROM rolls WHERE turn_id=?",
            (packet["id"],)):
        spec = json.loads(spec)
        recorded[check_id] = dict(turn_id=turn_id, check_id=check_id,
                                  base_revision=revision, spec=spec, result=json.loads(result))
    required = {key for key, row in recorded.items()
                if str(row["spec"].get("purpose", "")).startswith(magic.SCHEMA + ":")}
    seen, used, results = set(), set(), []
    for c in checks:
        request = magic.roll_request(c)
        key = c["check_id"]
        if c["turn_id"] != packet["id"] or c["revision"] != packet["expected_revision"]:
            raise ValueError("magic contract belongs to another turn or revision")
        if key in seen:
            raise ValueError("duplicate magic check")
        seen.add(key)
        row = recorded.get(key)
        if request is not None:
            if row is None:
                raise ValueError("authoritative magic roll missing")
            used.add(key)
        elif row is not None:
            raise ValueError("unexpected roll for deterministic magic contract")
        outcome = magic.resolve(c, row)
        results.append({"contract": c, "receipt": row, "outcome": outcome})
    if used != required:
        raise ValueError("unused or unregistered magic roll")
    return results
