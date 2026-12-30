import unittest
from rpg_engine import magic_rules as m


def example(**changes):
    values = dict(turn_id="synthetic.1", check_id="attempt.1", revision=7,
                  effect="synthetic effect", mode="cast", availability="established",
                  knowledge="theory", missing=[], evidence="synthetic observation",
                  chance=40, success="effect occurs", failure="effect does not occur")
    values.update(changes)
    return m.plan(**values)


def receipt(c, die):
    r = m.roll_request(c)
    return dict(turn_id=r["turn_id"], check_id=r["check_id"],
                base_revision=r["expected_revision"],
                spec={k: r[k] for k in ("count", "sides", "modifier", "purpose")},
                result=dict(dice=[die], modifier=0, total=die))


class MagicRulesTests(unittest.TestCase):
    def test_boundary_and_repeat(self):
        c = example()
        self.assertEqual(m.resolve(c, receipt(c, 40))["status"], "success")
        self.assertEqual(m.resolve(c, receipt(c, 41))["status"], "failure")
        self.assertEqual(m.resolve(c, receipt(c, 40)), m.resolve(c, receipt(c, 40)))

    def test_known_future_cast_is_blocked(self):
        c = example(availability="future", knowledge="mastered", chance=100)
        self.assertIsNone(m.roll_request(c))
        self.assertEqual(m.resolve(c)["status"], "blocked")

    def test_future_experiment_is_not_ready_spell(self):
        c = example(mode="experiment", availability="future", knowledge="unknown")
        self.assertIsNotNone(m.roll_request(c))

    def test_missing_prerequisite(self):
        c = example(missing=["material"], chance=100)
        self.assertEqual(m.resolve(c)["status"], "blocked")

    def test_unknown_cast(self):
        self.assertIsNone(m.roll_request(example(knowledge="unknown")))

    def test_certain_outcomes(self):
        for chance, status in [(0, "failure"), (100, "success")]:
            c = example(chance=chance)
            self.assertIsNone(m.roll_request(c))
            self.assertEqual(m.resolve(c)["status"], status)

    def test_no_fake_roll_for_certain(self):
        with self.assertRaises(ValueError):
            m.resolve(example(chance=100), receipt(example(), 1))

    def test_changed_contract(self):
        c = example()
        r = receipt(c, 20)
        with self.assertRaises(ValueError):
            m.resolve(example(chance=60), r)
        c["chance"] = 60
        with self.assertRaises(ValueError):
            m.resolve(c, r)

    def test_revision_and_check_binding(self):
        c = example()
        for key, value in [("base_revision", 8), ("check_id", "other")]:
            r = receipt(c, 20)
            r[key] = value
            with self.assertRaises(ValueError):
                m.resolve(c, r)

    def test_invalid_receipts(self):
        c = example()
        for result in [{"dice": [0], "modifier": 0, "total": 0},
                       {"dice": [True], "modifier": 0, "total": 1},
                       {"dice": [50], "modifier": 0, "total": 1}]:
            r = receipt(c, 20)
            r["result"] = result
            with self.assertRaises(ValueError):
                m.resolve(c, r)
        with self.assertRaises(ValueError):
            m.resolve(c)

    def test_invalid_probability(self):
        for chance in (-1, 101, True, 40.0):
            with self.assertRaises(ValueError):
                example(chance=chance)


if __name__ == "__main__":
    unittest.main()
