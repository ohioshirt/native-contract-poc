"""Issue #5: distinguish reaching a stale reply from observing the next allocation."""
import argparse
from pathlib import Path

from verification.async_contract import expected_traces, oracle
from verification.async_id_comparison import run_group
from verification.async_translation import EXPIRE, LOGIN, fixed, response, search
from verification.async_verify import ROOT
from verification.io import load_contract, write_document


def groups(spec):
    _, rows = expected_traces(spec)
    extended, = [r for r in rows if r["scenario"] == "canceled-success-after-logout-new-request"]
    if extended["events"][-1] != EXPIRE:
        raise ValueError("expected the Issue #5 extension")
    baseline = [{**r, "events": r["events"][:-1]} if r is extended else r for r in rows]
    yield "baseline", baseline
    yield "fixed", list(fixed())
    yield "search", list(search())
    yield "independent", [{"scenario": "reissue-after-old-failure", "nextRequestId": 1,
                           "events": [LOGIN, EXPIRE, response("RefreshSucceeded", 1), EXPIRE,
                                      response("RefreshFailed", 1), response("RefreshSucceeded", 2), EXPIRE]}]
    yield "logout", [extended]


def history(steps):
    issued = set()
    pending = None
    hits = {}
    for i, step in enumerate(steps):
        reply = step["event"].get("requestId")
        if pending is not None and reply is not None and reply != pending:
            kind = "issued" if reply in issued else "lower_unissued" if reply < pending else "future"
            hits.setdefault(kind, {"trigger": i, "observe": None})
        requests = [e["requestId"] for e in step["effects"] if e["effect"] == "RequestTokenRefresh"]
        if requests or step["rejection"] == "RequestIdExhausted":
            for hit in hits.values():
                if hit["observe"] is None and i > hit["trigger"]:
                    hit["observe"] = i
        issued.update(requests)
        pending = step["pendingRequestId"]
    return hits


def measure(rows, report, spec):
    histories = {}
    for row in rows:
        trace = oracle(row["scenario"], row["events"], spec, row.get("nextRequestId"))
        histories[row["scenario"]] = history(trace["steps"])
    report["coverage"] = {}
    for kind in ("issued", "lower_unissued", "future"):
        hits = [h[kind] for h in histories.values() if kind in h]
        report["coverage"][kind] = {"reached": len(hits),
                                    "observed": sum(h["observe"] is not None for h in hits)}
    for variant in ("smaller", "mismatch"):
        for diff in report[variant]["differences"]:
            diff["history"] = histories[diff["input"]["scenario"]]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    spec, _ = load_contract()
    runners = {"swift": ROOT / "ios/.build/debug/AsyncTraceRunner",
               "kotlin": ROOT / "android/async-library/build/install/async-library/bin/async-library"}
    for name in ("smaller", "mismatch"):
        runners[name] = args.work.resolve() / name / ".build/debug/AsyncTraceRunner"
    results = {}
    for group, rows in groups(spec):
        results[group] = run_group(args.output / group, rows, runners, spec)
        measure(rows, results[group], spec)
    write_document(results, args.output / "summary.json")


if __name__ == "__main__":
    main()
