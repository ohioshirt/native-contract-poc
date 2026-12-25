import unittest

from verification.async_contract import MAX_ID, oracle
from verification.async_counter import history
from verification.async_translation import EXPIRE, LOGIN, response
from verification.io import load_contract


class CounterHistoryTests(unittest.TestCase):
    def scan(self, events, seed=1):
        spec, _ = load_contract()
        return history(oracle("test", events, spec, seed)["steps"])

    def test_order_is_not_issuance(self):
        events = [LOGIN, EXPIRE, response("RefreshRejected", 1), response("RefreshSucceeded", 5),
                  response("RefreshSucceeded", 4), EXPIRE]
        self.assertEqual(self.scan(events, 4), {
            "lower_unissued": {"trigger": 2, "observe": 5},
            "future": {"trigger": 3, "observe": 5},
        })

    def test_only_later_exhaustion_observes_counter(self):
        stale = response("RefreshRejected", MAX_ID - 1)
        events = [LOGIN, EXPIRE, response("RefreshSucceeded", MAX_ID - 1), EXPIRE,
                  stale, stale, EXPIRE, response("RefreshSucceeded", MAX_ID)]
        self.assertEqual(self.scan(events, MAX_ID - 1), {"issued": {"trigger": 4, "observe": None}})
        self.assertEqual(self.scan(events + [EXPIRE], MAX_ID - 1),
                         {"issued": {"trigger": 4, "observe": 8}})
