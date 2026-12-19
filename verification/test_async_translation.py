import unittest
from copy import deepcopy

from verification.async_contract import MAX_ID, oracle, validate_input
from verification.async_translation import evaluate, first_difference, fixed, passed, search, translate
from verification.io import load_contract


class TranslationTest(unittest.TestCase):
    def setUp(self):
        self.spec, _ = load_contract()
        self.rows = validate_input({"scenarios": list(fixed())}, self.spec)
        self.steps = [oracle(r["scenario"], r["events"], self.spec, r["nextRequestId"])["steps"]
                      for r in self.rows]

    def test_inputs(self):
        base, shifted = self.rows
        self.assertEqual([4, 104], [base["nextRequestId"], shifted["nextRequestId"]])
        self.assertEqual([101, 104], [e["requestId"] for e in shifted["events"][2:]])
        generated = validate_input({"scenarios": list(search())}, self.spec)
        for row in generated:
            self.assertNotEqual(base["events"], row["events"])
            self.assertIn({"event": "Logout"}, row["events"])
            self.assertLess(row["nextRequestId"] + len(row["events"]), MAX_ID)

    def test_bounds(self):
        base = self.rows[0]
        for k in (-4, -1, MAX_ID - 5, MAX_ID):
            with self.assertRaises(ValueError):
                translate(base, k)

    def test_observations(self):
        left, right = self.steps
        self.assertIsNone(first_difference(left, right, 100))
        for key, value in (("state", "LoggedOut"), ("rejection", "RequestIdExhausted"),
                           ("pendingRequestId", None), ("pendingRequestId", 4),
                           ("effects", []), ("effects", [{"effect": "RequestTokenRefresh", "requestId": 4}])):
            with self.subTest(key=key, value=value):
                changed = [*right]
                changed[1] = {**right[1], key: value}
                self.assertEqual(first_difference(left, changed, 100), 1)
        left[1]["effects"].append({"effect": "ClearCredentials"})
        right[1]["effects"].insert(0, {"effect": "ClearCredentials"})
        self.assertEqual(first_difference(left, right, 100), 1)

    def test_oracle_shares_id_specific_error(self):
        traces = [{"scenario": row["scenario"], "steps": steps}
                  for row, steps in zip(self.rows, self.steps)]
        traces[0]["steps"][2].update(state="Unauthenticated", pendingRequestId=None,
                                     effects=[{"effect": "ClearCredentials"}])
        result = evaluate({"traces": traces}, self.rows, deepcopy(traces), self.spec)
        self.assertEqual(result["translationOnly"], 1)
        self.assertEqual(result["translation"]["first"]["difference"]["step"], 2)
        self.assertEqual(result["oracle"]["failedPairs"], 0)

    def test_gate_requires_matching_detections(self):
        clean = {"translation": {"failedPairs": 0}, "oracle": {"failedPairs": 0}}
        mutant = {"translation": {"failedPairs": 1, "first": {"difference": {"step": 2}}},
                  "oracle": {"failedPairs": 1}, "translationOnly": 0, "oracleOnly": 0}
        report = {"swift": clean, "kotlin": clean, "mutant": mutant, "pairs": 1, "differential": []}
        self.assertTrue(passed(report, 1, 1, 2))
        self.assertFalse(passed(report, 1, 1, 3))
        self.assertFalse(passed(report, 1, 2, 2))
        report["pairs"] = 2
        mutant.update(translationOnly=1, oracleOnly=1)
        self.assertFalse(passed(report, 2, 1, 2))

    def test_common_error_is_invisible(self):
        expected = [{"scenario": row["scenario"], "steps": steps}
                    for row, steps in zip(self.rows, self.steps)]
        actual = deepcopy(expected)
        for trace in actual:
            trace["steps"][1]["effects"] = []
        result = evaluate({"traces": actual}, self.rows, expected, self.spec)
        self.assertEqual(result["oracleOnly"], 1)
        self.assertEqual(result["translation"]["failedPairs"], 0)

        actual[1]["steps"].pop()
        with self.assertRaisesRegex(ValueError, "step count mismatch"):
            evaluate({"traces": actual}, self.rows, expected, self.spec)
