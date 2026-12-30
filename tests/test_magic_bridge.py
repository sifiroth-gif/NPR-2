import json
import sqlite3
import unittest
from rpg_engine import magic_bridge as b, magic_rules as m


class MagicBridgeTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.addCleanup(self.con.close)
        self.con.execute("CREATE TABLE rolls (turn_id, check_id, base_revision, spec, result)")
        self.current = {"revision": 7, "setup_json": json.dumps({"rules": {"magic_profile": b.PROFILE}})}
        self.packet = {"id": "test.turn", "expected_revision": 7, "magic_checks": []}

    def contract(self, **kw):
        args = dict(turn_id="test.turn", check_id="test.magic", revision=7, effect="test",
                    mode="cast", availability="established", knowledge="practised",
                    missing=[], evidence="test", chance=60, success="yes", failure="no")
        args.update(kw)
        return m.plan(**args)

    def store(self, c, die=50):
        req = m.roll_request(c)
        spec = {key: req[key] for key in ("count", "sides", "modifier", "purpose")}
        self.con.execute("INSERT INTO rolls VALUES (?,?,?,?,?)",
                         (req["turn_id"], req["check_id"], req["expected_revision"],
                          json.dumps(spec), json.dumps(dict(dice=[die], modifier=0, total=die))))

    def test_exact_record(self):
        c = self.contract()
        self.store(c)
        self.packet["magic_checks"] = [c]
        result = b.verify_turn(self.con, self.current, self.packet)
        self.assertEqual(result[0]["outcome"]["status"], "success")

    def test_missing_record(self):
        self.packet["magic_checks"] = [self.contract()]
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)

    def test_unconsumed_record(self):
        self.store(self.contract())
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)

    def test_changed_probability(self):
        self.store(self.contract())
        self.packet["magic_checks"] = [self.contract(chance=99)]
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)

    def test_deterministic_and_duplicate(self):
        c = self.contract(chance=100)
        self.packet["magic_checks"] = [c]
        self.assertEqual(b.verify_turn(self.con, self.current, self.packet)[0]["outcome"]["status"], "success")
        self.packet["magic_checks"] = [c, c]
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)

    def test_legacy_isolation(self):
        self.current["setup_json"] = "{}"
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)
        del self.packet["magic_checks"]
        self.assertIsNone(b.verify_turn(self.con, self.current, self.packet))

    def test_profile_requires_explicit_list(self):
        del self.packet["magic_checks"]
        with self.assertRaises(ValueError):
            b.verify_turn(self.con, self.current, self.packet)

    def test_wrong_turn_or_revision(self):
        for c in [self.contract(turn_id="other"), self.contract(revision=8)]:
            self.packet["magic_checks"] = [c]
            with self.assertRaises(ValueError):
                b.verify_turn(self.con, self.current, self.packet)


if __name__ == "__main__":
    unittest.main()
