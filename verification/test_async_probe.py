import unittest

from verification.async_contract import MAX_ID, oracle, step
from verification.async_probe import prefixes, suffix
from verification.async_translation import EXPIRE, LOGIN, response
from verification.io import load_contract


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.spec, _ = load_contract()

    def test_distinct_allocations_including_corrupt_refreshing_pairs(self):
        for state, pending in [("Unauthenticated", None), ("Authenticated", None),
                               ("Refreshing", 1), ("Refreshing", MAX_ID)]:
            tail = suffix(state, pending)
            self.assertLessEqual(len(tail), 2)
            for initial in (1, 2, MAX_ID - 1, MAX_ID, None):
                phase, active, counter = state, pending, initial
                for event in tail:
                    result = step(self.spec, phase, active, counter, event)
                    phase = result["state"]
                    active = result["pendingRequestId"]
                    counter = result["nextRequestId"]
                if initial is None:
                    self.assertEqual(result["rejection"], "RequestIdExhausted")
                    self.assertEqual(result["effects"], [])
                else:
                    self.assertEqual(result["effects"], [
                        {"effect": "RequestTokenRefresh", "requestId": initial}])
                    self.assertIsNone(result["rejection"])

    def test_every_issued_stale_reply_only(self):
        stale = response("RefreshRejected", 4)
        events = [LOGIN, EXPIRE, response("RefreshSucceeded", 4), stale, EXPIRE,
                  response("RefreshRejected", 3), response("RefreshRejected", 6),
                  stale, stale, response("RefreshSucceeded", 5)]
        row = {"scenario": "mixed", "events": events, "nextRequestId": 4}
        trace = oracle("mixed", events, self.spec, 4)
        cuts = list(prefixes([row], [trace]))
        self.assertEqual([r["events"] for r, _ in cuts], [events[:8], events[:9]])
        for r, observation in cuts:
            self.assertEqual(r["nextRequestId"], 4)
            self.assertEqual(observation["pendingRequestId"], 5)
