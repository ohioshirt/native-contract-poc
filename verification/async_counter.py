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
                                      response("RefreshRejected", 1), response("RefreshSucceeded", 2), EXPIRE]}]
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
    parser.add_argument("--second", choices=("failure", "mismatch"), default="mismatch")
    args = parser.parse_args()
    spec, _ = load_contract()
    runners = {"swift": ROOT / "ios/.build/debug/AsyncTraceRunner",
               "kotlin": ROOT / "android/async-library/build/install/async-library/bin/async-library"}
    for name in ("smaller", args.second):
        runners[name] = args.work.resolve() / name / ".build/debug/AsyncTraceRunner"
    results = {}
    if args.second == "failure":
        from verification.async_probe import probe_groups
        batches = probe_groups(spec)
    else:
        batches = ((name, rows, None) for name, rows in groups(spec))
    for group, rows, added in batches:
        results[group] = run_group(args.output / group, rows, runners, spec)
        if added is None:
            measure(rows, results[group], spec)
        else:
            results[group]["suffix_steps"] = added
    write_document(results, args.output / "summary.json")


if __name__ == "__main__":
    main()
