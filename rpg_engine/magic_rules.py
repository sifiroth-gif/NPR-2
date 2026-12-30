"""Pure staging-only magic adjudication; no live state or RNG access."""
from hashlib import sha256
import json

SCHEMA = "npr2-magic-check/1"
AVAILABILITY = {"established", "author_reconstruction", "unresolved", "future"}
KNOWLEDGE = {"unknown", "theory", "practised", "mastered"}
MODES = {"cast", "experiment"}


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("nonempty text required")
    return value


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("invalid integer")
    return value


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def plan(*, turn_id, check_id, revision, effect, mode, availability, knowledge,
         missing, evidence, chance, success, failure):
    """Build a fixed contract; missing prerequisites and known outcomes never roll.

    All facts, evidence and proposed outcomes are supplied by the arbiter.
    A contract records the decision, rather than proving the facts true.
    """
    for value in (turn_id, check_id, effect, evidence, success, failure):
        _text(value)
    _integer(revision, 0, 2**63 - 2)
    if mode not in MODES or availability not in AVAILABILITY or knowledge not in KNOWLEDGE:
        raise ValueError("invalid classification")
    if not isinstance(missing, list):
        raise ValueError("missing must be a list")
    missing = [_text(value) for value in missing]
    _integer(chance, 0, 100)
    if mode == "cast" and (availability in {"future", "unresolved"} or knowledge == "unknown"):
        status = "blocked"
    elif missing:
        status = "blocked"
    elif chance == 0:
        status = "certain_failure"
    elif chance == 100:
        status = "certain_success"
    else:
        status = "check"
    if status == "check" and success == failure:
        raise ValueError("uncertain check must distinguish outcomes")
    body = dict(schema=SCHEMA, turn_id=turn_id, check_id=check_id,
                revision=revision, effect=effect, mode=mode,
                availability=availability, knowledge=knowledge,
                missing=missing, evidence=evidence, chance=chance,
                success=success, failure=failure, status=status)
    return dict(body, digest=_digest(body))


def _verified(contract):
    if not isinstance(contract, dict):
        raise ValueError("invalid contract")
    body = {key: value for key, value in contract.items() if key != "digest"}
    if body.get("schema") != SCHEMA or _digest(body) != contract.get("digest"):
        raise ValueError("contract digest mismatch")
    # Rebuild rather than trusting supplied derived status or extra fields.
    params = {k: v for k, v in body.items() if k not in {"schema", "status"}}
    try:
        if plan(**params) != contract:
            raise ValueError("invalid derived contract")
    except TypeError as exc:
        raise ValueError("invalid contract fields") from exc
    return contract


def roll_request(contract):
    """Arguments for existing Campaign.roll; no dice are generated here."""
    c = _verified(contract)
    if c["status"] != "check":
        return None
    return dict(turn_id=c["turn_id"], check_id=c["check_id"],
                expected_revision=c["revision"], count=1, sides=100,
                modifier=0, purpose=SCHEMA + ":" + c["digest"])


def resolve(contract, receipt=None):
    """Interpret a matching receipt. Caller must verify it in the real store."""
    c = _verified(contract)
    request = roll_request(c)
    status = c["status"]
    if request is None:
        if receipt is not None:
            raise ValueError("unexpected roll for deterministic action")
        if status == "blocked":
            return {"status": "blocked", "outcome": None, "digest": c["digest"]}
        won = status == "certain_success"
    else:
        if not isinstance(receipt, dict):
            raise ValueError("matching roll receipt required")
        expected = dict(count=1, sides=100, modifier=0, purpose=request["purpose"])
        if (receipt.get("turn_id") != request["turn_id"] or
                receipt.get("check_id") != request["check_id"] or
                type(receipt.get("base_revision")) is not int or
                receipt["base_revision"] != request["expected_revision"] or
                _digest(receipt.get("spec")) != _digest(expected)):
            raise ValueError("roll receipt does not match fixed contract")
        result = receipt.get("result")
        if not isinstance(result, dict):
            raise ValueError("invalid roll result")
        dice = result.get("dice")
        if not isinstance(dice, list) or len(dice) != 1:
            raise ValueError("expected one die")
        die = _integer(dice[0], 1, 100)
        if type(result.get("modifier")) is not int or result["modifier"] != 0:
            raise ValueError("invalid modifier")
        if type(result.get("total")) is not int or result["total"] != die:
            raise ValueError("invalid total")
        won = die <= c["chance"]
    return {"status": "success" if won else "failure",
            "outcome": c["success"] if won else c["failure"], "digest": c["digest"]}
