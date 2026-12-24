"""Compare actual async observations under uniform request-ID translation."""
import argparse
import json
from itertools import product
from pathlib import Path
from time import perf_counter

from verification.async_contract import (
    MAX_ID, _wire_shape_errors, compare_documents, oracle, validate_input, validate_output,
)
from verification.async_verify import ROOT, _run
from verification.io import load_contract, read_document, write_document


def translate(row, k):
    seed = row["nextRequestId"] + k
    events = [{**e, "requestId": e["requestId"] + k} if "requestId" in e else e
              for e in row["events"]]
    # Each expiration can allocate at most once. Keep even the next counter below MAX.
    if not 1 <= seed or seed + sum(e["event"] == "TokenExpired" for e in events) >= MAX_ID:
        raise ValueError("counter outside translation domain")
    if any(not 1 <= e["requestId"] <= MAX_ID for e in events if "requestId" in e):
        raise ValueError("response outside translation domain")
    return {"scenario": f"{row['scenario']}/{k:+d}", "nextRequestId": seed, "events": events}


def response(name, ident):
    return {"event": name, "requestId": ident}


def pair(name, seed, events, k):
    row = {"scenario": name, "nextRequestId": seed, "events": events}
    yield translate(row, 0)
    yield translate(row, k)


# Issue #3 pins 64 pairs and 12 detections, so its input domain does not grow with the contract.
SEARCH_RESPONSES = ("RefreshSucceeded", "RefreshRejected")
LOGIN = {"event": "LoginSucceeded"}
EXPIRE = {"event": "TokenExpired"}


def fixed():
    yield from pair("fixed", 4, [LOGIN, EXPIRE, response("RefreshRejected", 1),
                                 response("RefreshSucceeded", 4)], 100)


def search():
    for seed, old, current, k in product(range(1, 9), SEARCH_RESPONSES, SEARCH_RESPONSES, (1, 1 << 53)):
        stale = response(old, seed)
        done = response(current, seed + 1)
        yield from pair(f"{seed}/{old}/{current}/{k}", seed, [
            LOGIN, EXPIRE, {"event": "Logout"}, LOGIN, EXPIRE, stale, stale, done, done,
        ], k)


def observation(step, k):
    pending = step["pendingRequestId"]
    effects = [(e["effect"], e["requestId"] + k if "requestId" in e else None)
               for e in step["effects"]]
    return step["state"], step["rejection"], None if pending is None else pending + k, effects


def first_difference(left, right, k):
    # Wire validation already matched event echoes and lengths against each input.
    for index, (a, b) in enumerate(zip(left, right)):
        if observation(a, k) != observation(b, 0):
            return index
    return None


def evaluate(document, rows, expected, spec):
    errors = _wire_shape_errors(document, expected, spec)
    if errors:
        raise ValueError(errors[0])
    traces = document["traces"]
    relation, reference = {}, {}
    for i in range(0, len(rows), 2):
        k = rows[i+1]["nextRequestId"] - rows[i]["nextRequestId"]
        a, b = traces[i]["steps"], traces[i+1]["steps"]
        step = first_difference(a, b, k)
        if step is not None:
            relation[i] = {"step": step, "actual": [a[step], b[step]]}
        errors = validate_output({"traces": traces[i:i+2]}, expected[i:i+2], spec)
        if errors:
            reference[i] = errors[0]

    def summarize(failures):
        first = next(iter(failures), None)
        return {"failedPairs": len(failures), "first": None if first is None else
                {"inputs": rows[first:first+2], "difference": failures[first]}}

    return {"translation": summarize(relation), "oracle": summarize(reference),
            "translationOnly": len(relation.keys() - reference.keys()),
            "oracleOnly": len(reference.keys() - relation.keys())}


def experiment(out, cases, runners, spec):
    out.mkdir(parents=True, exist_ok=True)
    rows = validate_input({"scenarios": list(cases)}, spec)
    source = out / "input.json"
    write_document({"scenarios": rows}, source)
    expected = [oracle(r["scenario"], r["events"], spec, r["nextRequestId"]) for r in rows]
    report = {"pairs": len(rows)//2, "scenarios": len(rows),
              "steps": sum(len(r["events"]) for r in rows)}
    actual = {}
    for name, path in runners.items():
        target = out / f"{name}.json"
        start = perf_counter()
        _run(name, path, source, target, out)
        elapsed = perf_counter() - start
        actual[name] = read_document(target)
        report[name] = evaluate(actual[name], rows, expected, spec)
        report[name]["runnerSeconds"] = round(elapsed, 6)
    report["differential"] = compare_documents(actual["swift"], actual["kotlin"], expected, spec)
    return report


def passed(report, pairs, detections, first_step):
    if report["differential"] or any(report[name][check]["failedPairs"]
                                     for name in ("swift", "kotlin") for check in ("translation", "oracle")):
        return False
    mutant = report["mutant"]
    return (report["pairs"] == pairs
            and mutant["translationOnly"] == mutant["oracleOnly"] == 0
            and all(mutant[check]["failedPairs"] == detections for check in ("translation", "oracle"))
            and mutant["translation"]["first"]["difference"]["step"] == first_step)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mutant", required=True, type=Path)
    args = parser.parse_args()
    spec, _ = load_contract()
    runners = {"swift": ROOT / "ios/.build/debug/AsyncTraceRunner",
               "kotlin": ROOT / "android/async-library/build/install/async-library/bin/async-library",
               "mutant": args.mutant.resolve()}
    results = {name: experiment(args.output / name, cases, runners, spec)
               for name, cases in (("fixed", fixed()), ("search", search()))}
    (args.output / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    print(args.output / "summary.json")
    # Pin the observed outcomes separately from the input generator.
    fixed_ok = passed(results["fixed"], pairs=1, detections=1, first_step=2)
    search_ok = passed(results["search"], pairs=64, detections=12, first_step=5)
    return 0 if fixed_ok and search_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
